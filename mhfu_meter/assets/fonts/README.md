# Bundled fonts

`ArchivoMeterCondensed-SemiBold.ttf` and `ArchivoMeterCondensed-Bold.ttf` are static instances of
[Archivo](https://github.com/Omnibus-Type/Archivo) (Omnibus-Type), renamed to the family "Archivo Meter Condensed".
Archivo has no Reserved Font Name; the renamed files make clear they are modified versions.

- SemiBold: wdth 83.5, wght 675 (weight class 600)
- Bold: wdth 84, wght 750 (weight class 700)
- License: SIL Open Font License 1.1, see `OFL.txt`.

Regenerate from the upstream variable font (needs fontTools):

    python3 tools/make_fonts.py "Archivo[wdth,wght].ttf"
