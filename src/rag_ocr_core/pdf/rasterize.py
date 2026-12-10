"""把指定頁換成同尺寸的點陣頁（沒有文字層），其餘頁原樣保留。

有的 PDF 在每一頁的內容流裡塞了整份文件的文字（只靠頁面窗口裁掉看不見的部分），文字層動輒數十萬字元。
Docling 的 docling-parse 要把整個內容流解完才吐出文字格，單頁耗時以分鐘到小時計；其中看得見的字只占一小部分。
這種頁的文字層不是這一頁的內容，換成點陣頁走辨字才是這一頁真正看得見的字。頁序與頁面尺寸不變，後續的頁碼與座標照用。
"""

from __future__ import annotations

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
