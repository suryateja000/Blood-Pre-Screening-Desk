# Latency & Turn-Taking Report

Measured using `time.perf_counter()` against the live `gemini-2.5-flash-native-audio-preview-12-2025` Live API (`thinking_budget=0`, `v1beta`) and FastAPI backend (`backend/main.py`).

> **Note on network & tunnel:** Local/Serveo tunnels only affect HTTP API calls (`backend/main.py`), not WebRTC media streams, which travel directly over LiveKit Cloud (`wss://blood-4yxvpyfo.livekit.cloud`).
> **Note on `start_click_to_first_audio_ms`:** Instrumented in `VoiceIntakeScreen.jsx` and `DonorJoinPage.jsx` (`console.log("start_click_to_first_audio_ms=...")`); not measured in a live browser session here because Chrome remote debugging was unavailable.

---

## 1. Baseline vs. Optimized Latency (A2 & A5)

### Backend HTTP & Server Timing (55 Donor Turns + 3 Coordinator Calls)
| Segment | Median (ms) | p95 (ms) |
|---|---:|---:|
| Coordinator `create-link` (`tool_http_ms`) | 6.4 | 204.8 |
| Coordinator `create-link` (`server_ms`) | 4.6 | 17.2 |
| Donor `submit_donor_answer` (`tool_http_ms`) | 3.6 | 4.6 |
| Donor `submit_donor_answer` (`server_ms`) | 2.4 | 3.4 |

### End-to-End Gemini Live Turn Timing
| Flow & Segment | Median (ms) | p95 (ms) | Notes |
|---|---:|---:|---|
| **Coordinator Baseline** `T1 -> T2` | 2012.0 | 2191.9 | 3 scripted calls |
| **Coordinator Baseline** `T2 -> T3` | 7.8 | 50.1 | FastAPI `create-link` |
| **Coordinator Baseline** `T3 -> T4` | 1550.1 | 1747.7 | > 1200 ms threshold |
| **Coordinator Baseline** `T1 -> T4` Total | **3749.8** | **3765.6** | |
| **Donor Baseline (Full JSON)** `T1 -> T2` | 2580.0 | 3276.2 | 5 calls (13 turns, 12 tool turns) |
| **Donor Baseline (Full JSON)** `T2 -> T3` | 5.9 | 6.3 | `tool_http_ms=5.1`, `server_ms=3.4` |
| **Donor Baseline (Full JSON)** `T3 -> T4` | 2028.9 | 2987.5 | > 1200 ms threshold |
| **Donor Baseline (Full JSON)** `T1 -> T4` Total | **4915.7** | **6149.3** | |
| **Donor Optimized (`{say, final}`)** `T1 -> T4` Total | **2812.1** | **4699.2** | 5 calls (15 turns), 42.8% median reduction |

### Bottleneck Decision (A3)
- `server_ms` (2.4–4.6 ms) and `tool_http_ms` (3.6–6.4 ms) are well below the 150 ms threshold, so no background DB write deferral was needed (per-job `httpx.AsyncClient` reuse is already in place).
- `T3 -> T4` exceeded 1.2 s in both flows (1550 ms coordinator, 2029 ms donor), so tool responses returned to the model were shrunk to `{"say": "<text>", "final": <bool>}` (Variant 2), reducing median `T1 -> T4` from **4915.7 ms** to **2812.1 ms**.
- Remaining latency above the 1.5 s target is bound by Gemini Live server-side audio-to-tool inference (`T1 -> T2`) and tool-to-audio synthesis (`T3 -> T4`).

---

## 2. VAD Turn-Taking Experiment (A4)

Tested over 5 scripted calls per configuration with a 600 ms mid-utterance pause (`"I last donated"` + 600 ms silence + `"maybe two months ago"`):

| Config | Median `T1 -> T4` (ms) | p95 `T1 -> T4` (ms) | Mid-pause Triggered Early / No Tool |
|---|---:|---:|---:|
| (a) `silence_duration_ms=400`, `START_HIGH`, `END_HIGH` *(kept)* | **978.6** | 988.1 | 5 / 5 |
| (b) `silence_duration_ms=600`, default sensitivities | 987.9 | 990.8 | 5 / 5 |
| (c) `silence_duration_ms=500`, `END_HIGH` only | 986.1 | **987.5** | 5 / 5 |

Config (a) achieved the lowest median response latency (978.6 ms) and is retained in `agent/agent.py`.
