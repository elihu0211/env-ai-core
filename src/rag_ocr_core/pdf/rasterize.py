"""把指定頁換成同尺寸、沒有文字層的點陣頁，其餘頁原樣保留。

給文字層超量的頁用（`text_layer.text_layer_overloaded`）：版面解析要解完整個內容流，換成點陣頁走辨字
取到的才是這一頁看得見的字。頁序與頁面尺寸不變，頁碼與座標照用。需要 ``pdf`` extra。
"""

import io
from pathlib import Path

import pypdfium2 as pdfium

_JPEG_QUALITY = 75


def rasterize_pages(source: Path, dest: Path, pages: frozenset[int], *, scale: int) -> None:
    """*source* 的第 *pages* 頁（1 起算）渲染成灰階 JPEG 點陣頁，連同其餘頁寫到 *dest*。"""
    src = pdfium.PdfDocument(str(source))
    out = pdfium.PdfDocument.new()
    try:
        out.import_pages(src, list(range(len(src))))
        for page_no in sorted(pages):
            index = page_no - 1
            page = src[index]
            try:
                width, height = page.get_size()
                jpeg = io.BytesIO()
                page.render(scale=scale).to_pil().convert("L").save(jpeg, "JPEG", quality=_JPEG_QUALITY)
            finally:
                page.close()
            out.del_page(index)
            blank = out.new_page(width, height, index=index)
            image = pdfium.PdfImage.new(out)
            jpeg.seek(0)
            image.load_jpeg(jpeg, inline=False)
            image.set_matrix(pdfium.PdfMatrix().scale(width, height))
            blank.insert_obj(image)
            blank.gen_content()
            blank.close()
        out.save(str(dest))
    finally:
        out.close()
        src.close()
