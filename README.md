# BF Boot Logo Creator

A native Python desktop editor for Betaflight analog OSD boot logos.

## Target format

- 288 × 72 pixels
- BMP export
- Exact RGB palette: black (0,0,0), white (255,255,255), green (0,255,0)
- Green is transparent on the OSD
- No antialiasing or intermediate colors in the exported image

## Run on Windows

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python main.py
```

## Current features

- Pixel-accurate 288×72 canvas and zoomed preview
- Text, rectangle, ellipse, line and imported image layers
- Layer visibility, ordering, rename and delete
- Move and resize objects on the canvas
- Undo/redo for canvas edits
- Exact-palette BMP export with validation
- Native project save/load in JSON with embedded image data

## Notes

The editor keeps a full-colour working document; export quantizes every pixel to the three supported colours. Green is the transparency key. Inspect the export preview before flashing it to a flight controller.
