| Modell | Denken | Code (164) | MATH L5 (74) | AIME 24/25 (60) | gesamt (298) | 95-%-Bereich | tok/s (Median) | abgeschnitten | Zeit |
|---|---|---|---|---|---|---|---|---|---|
| Qwen4 ohne Loop | high | 90.9 % | 100.0 % | 91.7 % | **93.3 %** | 90-96 % | 388.9 | 0 | 0.5 h |
| Qwen4 Loop x2 | low | 92.7 % | 98.6 % | 86.7 % | **93.0 %** | 89-95 % | 181.6 | 0 | 0.7 h |
| Qwen4 Loop x2 | high | 93.3 % | 100.0 % | 93.3 % | **95.0 %** | 92-97 % | 178.7 | 0 | 1.0 h |
| Qwen4 Loop x3 | low | 92.7 % | 100.0 % | 81.7 % | **92.3 %** | 89-95 % | 136.5 | 0 | 0.9 h |

Paarweise (gleiche 298 Aufgaben): `+a/-b` = Zeile richtig & Spalte falsch / umgekehrt; * = Vorzeichentest p < 0.05

| | Qwen4 ohne Loop high | Qwen4 Loop x2 low | Qwen4 Loop x2 high | Qwen4 Loop x3 low |
|---|---|---|---|---|
| Qwen4 ohne Loop high | - | +8/-7 | +3/-8 | +11/-8 |
| Qwen4 Loop x2 low | +7/-8 | - | +3/-9 | +9/-7 |
| Qwen4 Loop x2 high | +8/-3 | +9/-3 | - | +12/-4 |
| Qwen4 Loop x3 low | +8/-11 | +7/-9 | +4/-12 | - |

Noch nicht fertig:
- Qwen4 Loop x3 / xhigh: 285/298 Aufgaben
- Qwen3.8 ohne Loop / medium: 78/298 Aufgaben
- Qwen3.8 ohne Loop / xhigh: 78/298 Aufgaben
- Qwen3.8 Loop x2 / medium: 78/298 Aufgaben
- Qwen3.8 Loop x2 / xhigh: 78/298 Aufgaben
