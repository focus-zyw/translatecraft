# Persistent stream-json Warm Workers Instead of Stateless CLI Calls

Invoking `agy.exe -p` per translation incurs a ~7.4-second cold-start penalty (session bootstrap plus tool registry initialization), which breaks the sub-2-second interactive budget of the **Ghost HUD**. We instead maintain long-lived `agy.exe --input-format stream-json --output-format stream-json` **Warm Worker** processes inside an isolated empty sandbox directory with tool permissions denied, cutting subsequent turns to ~1.7 seconds via prompt caching and performing **Silent Rotation** every 16 turns so growing conversation history never slows responses or leaks context across unrelated translations.

## Consequences

- **Gear 1** warms silently at startup; **Gear 2** warms lazily on demand and reaps itself after 10 minutes of idle time to conserve memory.
- CLI invocations (`--once`, `--polish`, `--file`) route through the local running **Workbench** loopback endpoint whenever available rather than spawning a cold `agy.exe` process.
