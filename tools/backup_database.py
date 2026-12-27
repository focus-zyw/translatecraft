"""Create a standalone, verified copy of a TranslateCraft main database."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory


def _check_destination(path):
    if path.name.lower().endswith(("-wal", "-shm", "-journal")):
        raise ValueError("请勿使用 SQLite 日志文件名")
    if any(os.path.lexists(str(path) + suffix) for suffix in ("", "-wal", "-shm", "-journal")):
        raise FileExistsError("目标数据库或日志已存在，请使用新的文件名")


def _verify(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("数据库完整性检查失败")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("数据库外键检查失败")
    if db.execute("""SELECT 1 FROM personal_materials m
                     LEFT JOIN material_versions v ON v.material_id=m.id
                     GROUP BY m.id HAVING count(v.version) != m.current_version
                     OR min(v.version) != 1 OR max(v.version) != m.current_version
                     OR m.current_version < 1 LIMIT 1""").fetchone():
        raise ValueError("个人材料版本不完整")


def snapshot(source, destination, *, progress=None):
    _check_destination(destination)
    with TemporaryDirectory(dir=destination.parent) as folder:
        staged = Path(folder) / "snapshot.db"
        staged.touch(mode=0o600)
        with closing(sqlite3.connect(source.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as db:
            # Pin one committed view across all backup steps, even under continuous WAL writes.
            db.execute("BEGIN")
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            required = {"translation_records", "translation_cache", "personal_materials",
                        "material_versions", "material_schedule", "vocabulary_mastery"}
            if not required <= tables:
                raise ValueError("请选择当前版本的 TranslateCraft 主数据库")
            with closing(sqlite3.connect(staged)) as out:
                db.backup(out, pages=128, progress=progress)
                if out.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
                    raise ValueError("无法生成独立的数据库文件")
        # Verify exactly the file to be published, without sidecars.
        with closing(sqlite3.connect(staged.resolve().as_uri() + "?immutable=1", uri=True)) as check:
            _verify(check)
        _check_destination(destination)
        # Even a concurrent creator must win over us. Never replace a live database.
        os.link(staged, destination)


def main():
    parser = argparse.ArgumentParser(description="备份 TranslateCraft 主数据库到新文件（可在线运行）")
    parser.add_argument("source", type=Path, help="现有主数据库")
    parser.add_argument("destination", type=Path, help="新的本地数据库路径")
    args = parser.parse_args()
    try:
        snapshot(args.source, args.destination)
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.exit(1, f"备份失败：{exc}。请检查路径、空间和本地硬链接支持。\n")
    print(f"主数据库已备份并通过校验：{args.destination}")


if __name__ == "__main__":
    main()
