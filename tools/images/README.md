# Images for the docs

These scripts draw the SVG files in [docs/images](../../docs/images). They need Python 3 and
numpy. Run them again after a change, `logo.py` before `overview.py`:

```
python logo.py
python overview.py
python dynamic_bed_mesh.py
```

`common.py` holds the colours and the bed movement measured on one K2 Plus.
