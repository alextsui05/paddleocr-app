"""Download the OCR models into ~/.paddlex at image build time, so containers start without
downloading them. Builds the same pipeline the server uses (app.ocr.load). Run from the repo
root with OCR_DEVICE=cpu on a builder that has no GPU."""
from app import ocr

ocr.load()
ocr.warm_up()  # one inference, so a broken install fails the build rather than the first request
print("OCR models downloaded and checked")
