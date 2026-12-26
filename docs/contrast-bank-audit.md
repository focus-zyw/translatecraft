# 山岚发音实验室 · P4.1-C 易混音词库审校清单

- **数据格式版本 (`schemaVersion`)**：`1`
- **内容版本 (`contentVersion`)**：`2.0.0`
- **总有效音组**：`35` 组（元音 `11` 组 / 辅音 `17` 组 / 专项 `7` 组）
- **总已审校词对**：`484` 对（未审校 `draft` 条目：`0` 对，均未进入默认题库）
- **已审校句中辨音句框**：`62` 条
- **离线核验来源**：`CMUdict 1.1.3`（BSD-2-Clause）音素序列与重音逐词核验 + `ECDICT`（MIT）常用度与释义校对 + `Misaki UK` 英式同音/合流交叉排查（标记 `0` 处口音说明或禁用项）。

## 逐组清单与审校状态

| # | 组 ID | 类别 | 对立标识 | 名称 | 有效词对 | 句框数 | 适用口音 | 审校状态 | 备注与来源 |
|---:|---|---|---|---|---:|---:|---|---|---|
| 1 | `vowel-kit-fleece` | vowel | `/ɪ–iː/` | 短元音 /ɪ/ 与长元音 /iː/ | 16 | 3 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 2 | `vowel-dress-trap` | vowel | `/ɛ–æ/` | 前元音 /ɛ/ 与 /æ/ | 16 | 2 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 3 | `vowel-foot-goose` | vowel | `/ʊ–uː/` | 后元音 /ʊ/ 与 /uː/ | 9 | 1 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 4 | `vowel-trap-strut` | vowel | `/æ–ʌ/` | 前低元音 /æ/ 与央元音 /ʌ/ | 16 | 2 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 5 | `vowel-palm-strut` | vowel | `/ɑ–ʌ/` | 低后元音 /ɑ/ 与央元音 /ʌ/ | 15 | 1 | en-US, en-GB | verified | 英式口音中 hot/lock/cop 等词元音为 /ɒ/，仍与 /ʌ/ 保持清晰对立。 |
| 6 | `vowel-palm-thought` | vowel | `/ɑ–ɔː/` | 低后元音 /ɑ/ 与圆唇 /ɔː/ | 12 | 2 | en-US, en-GB | verified | 部分北美口音存在 cot–caught 合流（如 don/dawn）；r 前音对（car/core）在英美均稳定区分。 |
| 7 | `vowel-face-dress` | vowel | `/eɪ–ɛ/` | 双元音 /eɪ/ 与单元音 /ɛ/ | 14 | 1 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 8 | `vowel-face-trap` | vowel | `/eɪ–æ/` | 双元音 /eɪ/ 与前低元音 /æ/ | 14 | 1 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 9 | `vowel-goat-thought` | vowel | `/oʊ–ɔː/` | 双元音 /oʊ/ 与后圆元音 /ɔː/ | 14 | 1 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 10 | `vowel-price-face` | vowel | `/aɪ–eɪ/` | 双元音 /aɪ/ 与 /eɪ/ | 14 | 1 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 11 | `vowel-nurse-thought` | vowel | `/ɝ–ɔː/` | 央卷舌 /ɝ/ 与后圆 /ɔː/ | 10 | 1 | en-US, en-GB | verified | 美式带卷舌 /ɝ/，英式为非卷舌 /ɜː/，两组对立在英美口音中均成立。 |
| 12 | `cons-s-theta` | consonant | `/s–θ/` | 齿龈擦音 /s/ 与齿间擦音 /θ/ | 15 | 2 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 13 | `cons-l-r` | consonant | `/l–ɹ/` | 边近音 /l/ 与近音 /ɹ/ | 14 | 3 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 14 | `cons-v-w` | consonant | `/v–w/` | 唇齿擦音 /v/ 与唇软腭近音 /w/ | 12 | 1 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 15 | `cons-n-ng` | consonant | `/n–ŋ/` | 前鼻音 /n/ 与后鼻音 /ŋ/ | 14 | 2 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 16 | `cons-esh-ch` | consonant | `/ʃ–tʃ/` | 擦音 /ʃ/ 与塞擦音 /tʃ/ | 14 | 3 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 17 | `cons-theta-f` | consonant | `/θ–f/` | 齿间擦音 /θ/ 与唇齿擦音 /f/ | 12 | 4 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 18 | `cons-eth-d` | consonant | `/ð–d/` | 浊齿间擦音 /ð/ 与浊齿龈塞音 /d/ | 12 | 4 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 19 | `cons-v-f` | consonant | `/v–f/` | 浊唇齿擦音 /v/ 与清唇齿擦音 /f/ | 16 | 4 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 20 | `cons-n-l` | consonant | `/n–l/` | 鼻音 /n/ 与边近音 /l/ | 16 | 4 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 21 | `cons-s-esh` | consonant | `/s–ʃ/` | 齿龈擦音 /s/ 与龈后擦音 /ʃ/ | 14 | 1 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 22 | `cons-s-z` | consonant | `/s–z/` | 清擦音 /s/ 与浊擦音 /z/ | 15 | 1 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 23 | `cons-ch-jh` | consonant | `/tʃ–dʒ/` | 清塞擦音 /tʃ/ 与浊塞擦音 /dʒ/ | 14 | 1 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 24 | `cons-p-b` | consonant | `/p–b/` | 清塞音 /p/ 与浊塞音 /b/ | 16 | 1 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 25 | `cons-t-d` | consonant | `/t–d/` | 清塞音 /t/ 与浊塞音 /d/ | 16 | 1 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 26 | `cons-k-g` | consonant | `/k–ɡ/` | 清软腭塞音 /k/ 与浊软腭塞音 /ɡ/ | 15 | 1 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 27 | `cons-eth-z` | consonant | `/ð–z/` | 齿间浊擦音 /ð/ 与齿龈浊擦音 /z/ | 7 | 1 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 28 | `cons-m-n` | consonant | `/m–n/` | 双唇鼻音 /m/ 与齿龈鼻音 /n/ | 16 | 1 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 29 | `special-final-consonant` | special | `清尾 vs 浊尾` | 专项 · 词尾辅音清浊与收尾 | 16 | 2 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 30 | `special-clusters` | special | `单辅 vs 辅音群` | 专项 · 辅音群（单辅音 vs 辅音群） | 14 | 2 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 31 | `special-dark-l` | special | `无尾L vs 暗L ɫ` | 专项 · 词尾暗 L (/ɫ/) | 14 | 2 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 32 | `special-epenthesis` | special | `紧缩拍 vs 增音节` | 专项 · 避免额外加元音（单拍 vs 增音节） | 12 | 2 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 33 | `special-ed-ending` | special | `-t·原形 vs -d·ɪd` | 专项 · -ed 词尾三变体（/t/ · /d/ · /ɪd/） | 14 | 1 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 34 | `special-s-ending` | special | `-s·单数 vs -z·ɪz` | 专项 · -s / -es 词尾三变体（/s/ · /z/ · /ɪz/） | 14 | 2 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |
| 35 | `special-word-stress` | special | `名·前重 vs 动·后重` | 专项 · 词性重音（名词前重 vs 动词后重） | 12 | 0 | en-US, en-GB | verified | 全量通过 CMUdict 校验 |

## 已知覆盖缺口与说明

1. **英式本地语音包依赖**：部分词对（如 cot–caught 合流词与非卷舌同音词）已在元数据标注 `disabledLocales` / `localeNoteZh`；本机如未安装 `en-GB` 系统语音包，英式朗读将提示安装语音包，但音标、规则与离线审校数据保持完整。
2. **词性重音专项语音驱动**：裸单词在部分本地 TTS 引擎中无法单靠拼写区分名词/动词重音，因此 `special-word-stress` 显式配置短语 `spokenText`（如 `a record` vs `to record`）以触发真实重音位置变化。
3. **句中辨音覆盖**：当前已审校 `62` 条双选项均符合语法与语义的句框，覆盖主要元音、辅音及专项组；其余词对在对照、盲听、ABX 与双词挑战模式全部可用，后续可按审校标准增量补充句框。
4. **ABX 音频来源边界**：离线本机语音及单音色 TTS 合成的 ABX 题目均明确标注「基础匹配 · 同源合成音」并独立记账，不冒充多录次真人对比。
