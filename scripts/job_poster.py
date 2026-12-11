"""Decode untrusted poster as unprivileged service user, emit only sanitized JPEG."""
import io
import sys
import warnings
from PIL import Image, ImageOps

MAX_INPUT=10*1024*1024
MAX_OUTPUT=768*1024
Image.MAX_IMAGE_PIXELS=20_000_000

def clean(raw):
    if not raw or len(raw)>MAX_INPUT:
        raise ValueError("Input size")
    with warnings.catch_warnings():
        warnings.simplefilter("error",Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(raw),formats=["JPEG","PNG","WEBP"]) as im:
            if im.width*im.height>20_000_000 or getattr(im,"n_frames",1)!=1:
                raise ValueError("Image dimensions or animation")
            im.load()
            image=ImageOps.exif_transpose(im)
            image.thumbnail((1800,1800),Image.Resampling.LANCZOS)
            if image.mode in ("RGBA","LA") or "transparency" in image.info:
                rgba=image.convert("RGBA")
                rgb=Image.new("RGB",rgba.size,"white")
                rgb.paste(rgba,mask=rgba.getchannel("A"))
            else:
                rgb=image.convert("RGB")
            for size in (1800,1400,1000,800):
                rgb.thumbnail((size,size),Image.Resampling.LANCZOS)
                for quality in (88,75,60):
                    out=io.BytesIO()
                    rgb.save(out,format="JPEG",quality=quality,optimize=True)
                    data=out.getvalue()
                    if len(data)<=MAX_OUTPUT:
                        return data
    raise ValueError("Image cannot be compressed")

if __name__=="__main__":
    try:
        sys.stdout.buffer.write(clean(sys.stdin.buffer.read(MAX_INPUT+1)))
    except Exception:
        sys.exit(1)
