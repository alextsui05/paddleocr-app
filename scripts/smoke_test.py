import sys
from paddleocr import PaddleOCR

path = sys.argv[1] if len(sys.argv) > 1 else "samples/sample.png"
ocr = PaddleOCR(
    use_doc_orientation_classify=False,
    use_doc_unwarping=False,
    use_textline_orientation=False,
    enable_mkldnn=False,
)
for res in ocr.predict(path):
    for text, score, poly in zip(res["rec_texts"], res["rec_scores"], res["rec_polys"]):
        print(f"{score:.3f}  {text}  {poly.tolist()}")
