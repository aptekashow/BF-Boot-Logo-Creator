# BF Boot Logo Creator

A native Windows desktop editor for Betaflight analog OSD boot logos, written in Python and PySide6.

## Target format

- Canvas: **288 × 72 pixels**
- Export: **24-bit BMP**
- Output colors are restricted to black (0,0,0), white (255,255,255), and green (0,255,0)
- Green is the transparency key on the OSD
- Export preview uses nearest-neighbour scaling so individual pixels remain visible

## Features

### Drawing and objects
- Add text, rectangles, ellipses, straight lines, and import PNG/JPG/BMP/WebP/GIF images
- Move objects directly on the canvas
- Duplicate and delete objects
- Edit text content, font family/style/size, and text color
- Set shape fill, outline color, and outline thickness
- Set exact X/Y position, scale, rotation, opacity, and shape dimensions
- Zoom with the mouse wheel and fit the canvas to the window

### Layers
- Layer list with visibility checkboxes
- Rename, reorder, lock/unlock, and delete layers
- Locked layers cannot be moved accidentally
- Layer names, visibility, transforms, and object styling survive project save/load

### History and projects
- Undo/redo for object creation, deletion, movement, property edits, layer changes, and text edits
- Native JSON project format with embedded image data
- Projects are editable and are not flattened until export

### Export
- Live preview at 3× pixel scale
- Three conversion modes:
  - **Nearest of 3 colors** — maps each pixel to the closest supported Betaflight color
  - **Black/white threshold** — separates dark and light pixels while preserving green-dominant pixels as transparency
  - **Floyd–Steinberg dithering** — error diffusion constrained to the exact three-color Betaflight palette
- BMP is reopened and validated after writing: dimensions and palette are checked

## Run from source (Windows 10/11)

Python 3.12 recommended.

```powershell
git clone https://github.com/aptekashow/BF-Boot-Logo-Creator.git
cd BF-Boot-Logo-Creator
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python main.py
```

## Build a standalone EXE

```powershell
pip install pyinstaller
pyinstaller --noconfirm --clean --windowed --name BF-Boot-Logo-Creator main.py
```

The executable is created in `dist\BF-Boot-Logo-Creator\` (one-folder build).

A Windows build is also produced by GitHub Actions and uploaded as an artifact on successful runs.

## Run tests

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
python -m unittest discover -s tests -v
```

## Important

The editor keeps a full-color working image. The exported Betaflight BMP is quantized to the three supported colors. Always inspect the export preview, especially after importing photographs or artwork, before flashing it to a flight controller.
