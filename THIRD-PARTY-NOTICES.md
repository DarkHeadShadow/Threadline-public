# Harmadik féltől származó összetevők

A Threadline saját forráskódja [Apache License 2.0](LICENSE) alatt áll. A felhasznált csomagok licencszövegei:
[THIRD-PARTY-LICENSES.txt](THIRD-PARTY-LICENSES.txt).

## GPL-es összetevők a Windows-telepítőben

A telepítő tartalmazza a PyAV 19.0.2 csomag FFmpeg 9.0.2 fordítását (pyav-ffmpeg 9.0.2-1), benne a **x264** és a **x265**
könyvtárat, amelyek **GNU GPL** licencűek (2-es vagy újabb változat). Ezért a **telepítő mint egész a
[GPL 3.0](licenses/GPL-3.0.txt) feltételei szerint terjeszthető**. A Threadline saját forráskódja ettől még Apache-2.0.
Az FFmpeg könyvtárai [LGPL 3.0](licenses/LGPL-3.0.txt) (vagy újabb) alatt állnak.

A megfelelő forráskód a telepítővel azonos GitHub-kiadás mellékletei között van:

| Fájl | Eredete | SHA-256 |
|---|---|---|
| `x264-b35605ace3ddf7c1a5d67a2eb553f034aef41d55.tar.bz2` | code.videolan.org/videolan/x264 | `6eeb82934e69fd51e043bd8c5b0d152839638d1ce7aa4eea65a3fedcf83ff224` |
| `x265_4.3.tar.gz` | github.com/Multicorewareinc/x265 | `83c53e4c8bbb8f1e33ed59e10a7d621d1d7801ca853910c3eb41f038b8ffb121` |
| `ffmpeg-9.0.2.tar.xz` | ffmpeg.org | `8c3850283eb25fa026482078a04051e0be17347b09ef81a0849bec15a96e002e` |
| `pyav-ffmpeg-9.0.2-1.tar.gz` | github.com/PyAV-Org/pyav-ffmpeg (build-leíró és javítások) | `f1d1cce5b20eba71675c1c5efdd90105f79223d40abcad2cd12a0735a0379c2e` |

Az FFmpeg fordításához használt további könyvtárak (dav1d, LAME, Opus, SVT-AV1, VMAF, libvpx, libwebp, libvpl, zlib,
libiconv) forrásának címét és ellenőrzőösszegét a `pyav-ffmpeg` archívum `scripts/pkg.py` fájlja adja meg.
