# Short GTA 6 — 7 secretos

- `GTA6_secretos_short.mp4`: el short final (1080x1920, 30 fps, 1:21)
- `guion/guion.md`: el guion
- `build/`: script.json (texto), tts.py (voz Kokoro, voz `em_alex`), music.py (música y SFX generados), render.py (montaje)

Para regenerarlo: `python3 build/tts.py <work>/vo em_alex build/script.json`, `python3 build/music.py <work>/sfx 90` y `python3 build/render.py <clip.mp4> <work> salida.mp4`.

# Shorts de nichos (IA)

- `nichos/out/gladiador.mp4` (1:29), `nichos/out/gato_gigante.mp4` (1:05) y `nichos/out/pelea.mp4` (0:50): 1080x1920 a 60 fps, clips de video IA interpolados a 72 fps (`ffmpeg minterpolate`) (Higgsfield, Seedance 2.6) + voz Chatterbox (`nichos/tts_chatterbox.py`, voz de referencia `nichos/voz_ref_alex.wav`) + música generada por código
- `nichos/<nicho>/script.json` (guion), `nichos/<nicho>/config.json` (tomas, títulos, rótulos)
- `nichos/out/pelea.mp4` (0:50): pelea cinemática con cámaras lentas, impactos y efectos de sonido de Epidemic Sound (vía Higgsfield); `python3 nichos/render_pelea.py nichos/pelea <work> salida.mp4`
- `nichos/textos_publicacion.md`: títulos, descripciones y hashtags por plataforma

Para regenerar (clips interpolados con `ffmpeg -i clip.mp4 -vf "minterpolate=fps=72:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1"`): `python3 build/tts.py <work>/vo em_alex nichos/<nicho>/script.json`, `python3 nichos/music_niche.py <work>/music.wav 80 epic|playful`, `python3 nichos/render_niche.py nichos/<nicho> <work> salida.mp4` (con los clips en `<work>/clips/`).
