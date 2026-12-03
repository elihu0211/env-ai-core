"""測試用 PDF 產生器：空白頁、影像頁，與含文字的最小 PDF。"""

import io

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c


def blank_page_pdf(pages: int = 1) -> bytes:
    """空白頁 PDF：與掃描影像一樣沒有任何可抽取的文字。"""
    pdf = pdfium.PdfDocument.new()
    for _ in range(pages):
        pdf.new_page(200, 200)
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def text_pdf() -> bytes:
    stream = b"BT /F1 24 Tf 20 100 Td (Hello PDF) Tj ET"
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return out


def _save(pdf: pdfium.PdfDocument) -> bytes:
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def _append_text_page(pdf: pdfium.PdfDocument) -> None:
    src = pdfium.PdfDocument(text_pdf())
    try:
        pdf.import_pages(src, pages=[0])
    finally:
        src.close()


def _append_image_page(pdf: pdfium.PdfDocument) -> None:
    page = pdf.new_page(200, 200)
    bitmap = pdfium.PdfBitmap.new_native(2, 2, pdfium_c.FPDFBitmap_BGR)
    image = pdfium.PdfImage.new(pdf)
    image.set_bitmap(bitmap)
    page.insert_obj(image)
    page.gen_content()


def mixed_scan_pdf() -> bytes:
    """前頁有字、後頁是沒有文字的影像頁。中間空白頁本身不該觸發辨字。"""
    pdf = pdfium.PdfDocument.new()
    _append_text_page(pdf)
    pdf.new_page(200, 200)
    _append_image_page(pdf)
    try:
        return _save(pdf)
    finally:
        pdf.close()


def trailing_blank_pdf() -> bytes:
    """有文字層的 PDF，最後一頁是沒有影像的空白頁。"""
    pdf = pdfium.PdfDocument.new()
    _append_text_page(pdf)
    _append_text_page(pdf)
    pdf.new_page(200, 200)
    try:
        return _save(pdf)
    finally:
        pdf.close()


def middle_scan_pdf() -> bytes:
    """五頁：第 2 頁是影像，其餘有字。前、中、後三頁取樣都有字。"""
    pdf = pdfium.PdfDocument.new()
    _append_text_page(pdf)
    _append_image_page(pdf)
    _append_text_page(pdf)
    _append_text_page(pdf)
    _append_text_page(pdf)
    try:
        return _save(pdf)
    finally:
        pdf.close()


def text_with_image_pdf() -> bytes:
    """有字的頁同時含影像。可用文字不因影像改走辨字。"""
    pdf = pdfium.PdfDocument.new()
    _append_text_page(pdf)
    page = pdf[0]
    bitmap = pdfium.PdfBitmap.new_native(2, 2, pdfium_c.FPDFBitmap_BGR)
    image = pdfium.PdfImage.new(pdf)
    image.set_bitmap(bitmap)
    page.insert_obj(image)
    page.gen_content()
    try:
        return _save(pdf)
    finally:
        pdf.close()


def _literal_text_pdf(literal: bytes) -> bytes:
    stream = b"BT /F1 12 Tf 20 100 Td (" + literal + b") Tj ET"
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    return _assemble(objs)


def _assemble(objs: list[bytes]) -> bytes:
    out = b"%PDF-1.4\n"
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return out


def unicode_text_pdf(text: str) -> bytes:
    """一頁 PDF，pdfium 抽出的文字就是 ``text``。"""
    codes = []
    bfchars = []
    for index, ch in enumerate(text):
        code = 0x21 + index
        codes.append(f"{code:02X}")
        bfchars.append(f"<{code:02X}> <{ord(ch):04X}>")
    stream = f"BT /F1 12 Tf 20 100 Td <{''.join(codes)}> Tj ET".encode()
    cmap = (
        "/CIDInit /ProcSet findresource begin\n"
        "12 dict begin\n"
        "begincmap\n"
        "/CMapName /Adobe-Identity-UCS def\n"
        "/CMapType 2 def\n"
        "1 begincodespacerange\n<00> <FF>\nendcodespacerange\n"
        f"{len(bfchars)} beginbfchar\n" + "\n".join(bfchars) + "\nendbfchar\n"
        "endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n"
    ).encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode 6 0 R >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(cmap), cmap),
    ]
    return _assemble(objs)


def punctuation_pdf() -> bytes:
    return _literal_text_pdf(b"!" * 25)


def digits_pdf() -> bytes:
    return _literal_text_pdf(b"12345678901234567890")


def english_pdf() -> bytes:
    return _literal_text_pdf(b"Hello world this is english text.")


def cid_pdf() -> bytes:
    return _literal_text_pdf(b"(cid:123)")


def half_garbled_pdf() -> bytes:
    return unicode_text_pdf("\ue000\ue000\ufffd\u0080\u0378" + "文" * 5)


def mostly_usable_pdf() -> bytes:
    return unicode_text_pdf("\ue000" * 4 + "文" * 6)


def form_xobject_pdf() -> bytes:
    """第 1 頁有字、第 2 頁無字且含 Form XObject（驗證 _has_image 巡覽表單物件不崩潰）。"""
    text_stream = b"BT /F1 24 Tf 20 100 Td (Hello PDF) Tj ET"
    do_stream = b"/Fm1 Do"
    form_stream = b"0 0 m 50 50 l S"
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 5 0 R "
        b"/Resources << /Font << /F1 6 0 R >> >> >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 7 0 R "
        b"/Resources << /XObject << /Fm1 8 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(text_stream), text_stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(do_stream), do_stream),
        b"<< /Type /XObject /Subtype /Form /BBox [0 0 100 100] /Length %d >>\nstream\n%s\nendstream"
        % (len(form_stream), form_stream),
    ]
    return _assemble(objs)


def lines_pdf(
    lines: list[tuple[float, float, str]],
    *,
    font_size: float = 20,
    media_box: tuple[int, int, int, int] = (0, 0, 600, 800),
    crop_box: tuple[int, int, int, int] | None = None,
    rotate: int = 0,
) -> bytes:
    """一頁 Helvetica 文字：每列 (x, y, 文字) 從使用者空間 (x, y) 起畫；可設 crop box 與 ``/Rotate``。"""
    ops = b"".join(
        b"BT /F1 %g Tf %g %g Td (%s) Tj ET\n" % (font_size, x, y, text.encode("latin-1")) for x, y, text in lines
    )
    page = b"<< /Type /Page /Parent 2 0 R /MediaBox [%d %d %d %d] " % media_box
    if crop_box is not None:
        page += b"/CropBox [%d %d %d %d] " % crop_box
    page += b"/Rotate %d /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>" % rotate
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        page,
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(ops), ops),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    return _assemble(objs)


def image_page_pdf(*, text: str = "", coverage: float = 1.0) -> bytes:
    """200×200 一頁：影像鋪滿 *coverage* 比例的頁寬（全高），可再加一行 *text*（Helvetica，ASCII）。"""
    content = b"q %d 0 0 200 0 0 cm /Im1 Do Q\n" % int(200 * coverage)
    for row, start in enumerate(range(0, len(text), 25)):  # 一行放不下，每 25 字換一行往下疊
        content += b"BT /F1 8 Tf 10 %d Td (%s) Tj ET\n" % (190 - row * 9, text[start : start + 25].encode("ascii"))
    image = (
        b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray"
        b" /BitsPerComponent 8 /Length 1 >>\nstream\n\x80\nendstream"
    )
    return _assemble(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> /XObject << /Im1 6 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            image,
        ]
    )


def path_shapes_pdf(*, shapes: int, text: str = "", size: float = 9.0) -> bytes:
    """一頁 A4：*shapes* 個字形大小（*size* pt 見方）的向量填色矩形，排成一列列；另有 *text*（Helvetica，ASCII）。

    模擬「中文是向量路徑畫的」的頁：看得見的字形是路徑物件，文字層只有 *text*。"""
    per_row = 40
    ops = b"".join(
        b"%g %g %g %g re f\n" % (40 + (i % per_row) * (size + 4), 780 - (i // per_row) * (size + 6), size, size)
        for i in range(shapes)
    )
    for row, start in enumerate(range(0, len(text), 80)):  # 一行放不下（頁寬外的字會被裁掉），每 80 字換一行往上疊
        ops += b"BT /F1 10 Tf 40 %d Td (%s) Tj ET\n" % (40 + row * 12, text[start : start + 80].encode("ascii"))
    return _assemble(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(ops), ops),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        ]
    )


def overloaded_text_layer_pdf(chars: int) -> bytes:
    """一頁 PDF，內容流只有一個文字物件，字元數為 *chars*；絕大多數字畫到頁面以外（被頁面窗口裁掉）。"""
    stream = b"BT /F1 6 Tf 20 100 Td (" + b"a" * chars + b") Tj ET"
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    return _assemble(objs)


def path_shapes_with_cjk_text_pdf(*, shapes: int, cjk_text: str, size: float = 9.0) -> bytes:
    """一頁 A4：*shapes* 個字形大小的向量填色矩形（像圖表的資料點），另有一段文字層裡的中文 *cjk_text*（圖說、標題）。

    模擬「圖表頁」：路徑多、但中文是真的文字層，不是路徑畫的。"""
    per_row = 40
    ops = b"".join(
        b"%g %g %g %g re f\n" % (40 + (i % per_row) * (size + 4), 780 - (i // per_row) * (size + 6), size, size)
        for i in range(shapes)
    )
    codes = [f"{0x21 + index:02X}" for index in range(len(cjk_text))]
    bfchars = [f"<{0x21 + index:02X}> <{ord(ch):04X}>" for index, ch in enumerate(cjk_text)]
    ops += f"BT /F1 10 Tf 40 40 Td <{''.join(codes)}> Tj ET\n".encode()
    cmap = (
        "/CIDInit /ProcSet findresource begin\n"
        "12 dict begin\n"
        "begincmap\n"
        "/CMapName /Adobe-Identity-UCS def\n"
        "/CMapType 2 def\n"
        "1 begincodespacerange\n<00> <FF>\nendcodespacerange\n"
        f"{len(bfchars)} beginbfchar\n" + "\n".join(bfchars) + "\nendbfchar\n"
        "endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n"
    ).encode()
    return _assemble(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(ops), ops),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode 6 0 R >>",
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(cmap), cmap),
        ]
    )
