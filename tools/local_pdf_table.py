"""Run bounded table OCR in its own process."""
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

def offline(event, _arguments):
    if event in {"socket.connect","socket.getaddrinfo","socket.sendto"}:
        raise RuntimeError("Table OCR is local only")

if __name__=="__main__":
    sys.addaudithook(offline)
    import cv2
    import numpy as np
    from core.pdf_rapid import rapid_reader

    source=Path(sys.argv[1])
    image=cv2.imdecode(np.frombuffer(source.read_bytes(),dtype=np.uint8),cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Unreadable table crop")
    image=cv2.resize(image,None,fx=2/3,fy=2/3,interpolation=cv2.INTER_AREA)
    result,_=rapid_reader(detect=True)(image)
    print(json.dumps({"size":list(image.shape[:2]),"boxes":result or []}))
