"""BCTC ngân hàng 2015–2025. Python 3.10+, openpyxl và lxml.

chot INPUT.xlsx OUTPUT.xlsx: nâng bản tổng hợp 17 chỉ tiêu lên bản chốt 14
chỉ tiêu, hoặc kiểm tra và xuất lại bản chốt. Hai sheet BCTC và Tra cứu.
hieu-chinh INPUT.xlsx OUTPUT.xlsx: chạy bước chốt cũ rồi áp bản hiệu chỉnh.
ocr OCR.zip DANH_MUC.xlsx OUTPUT.xlsx: tái chạy hai bước OCR cũ (7 chỉ tiêu).
Bản tổng hợp 17 chỉ tiêu là đầu vào trung gian đã qua rà PDF thủ công.
Mọi số tiền trong bảng BCTC tính bằng triệu đồng.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import re
import sys
import zipfile
import unicodedata
from collections import defaultdict, Counter
from decimal import Decimal
from pathlib import PurePosixPath
from lxml import html
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

def norm(s):
    s = unicodedata.normalize('NFD', s.lower().replace('đ', 'd'))
    return ' '.join(''.join((c for c in s if not unicodedata.combining(c))).split())
fields = {'Tổng tài sản': ('tong (?:cong )?tai san(?: co)?', 'Tổng tài sản có tại ngày kết thúc năm.'),
 'Tiền gửi khách hàng': ('tien gui (?:cua )?khach hang', 'Số dư tiền gửi của khách hàng cuối năm.'),
 'Cho vay khách hàng gộp': ('cho vay (?:cua )?khach hang',
                            'Dư nợ trước dự phòng. Dùng dòng chi tiết ngay trước dòng dự phòng.'),
 'Tổng vốn chủ sở hữu': ('(?:(?:tong (?:cong )?)?von (?:va cac quy )?(?:cua )?chu so huu|von va '
                         'cac quy|von va quy)',
                         'Tổng vốn chủ sở hữu hợp nhất cuối năm, gồm lợi ích không kiểm soát nếu '
                         'có.'),
 'Thu nhập lãi thuần': ('thu nhap lai thuan', 'Thu nhập lãi thuần trong cả năm.'),
 'Chi phí hoạt động': ('(?:tong )?chi phi hoat dong',
                       'Chi phí hoạt động cả năm, lưu trị tuyệt đối. Dấu gốc ở sheet Nguồn.'),
 'Lợi nhuận sau thuế': ('(?:tong )?loi nhuan sau thue(?: thu nhap doanh nghiep)?',
                        'Lợi nhuận sau thuế của toàn ngân hàng hợp nhất trong năm.')}

def factor(s):
    if re.search('trieu\\s*(?:vnd|dong)|vnd\\s*million|million\\s*vnd', s):
        return Decimal(1)
    if re.search('(nghin|ngan|ty|thousand|billion)\\s*(vnd|dong)', s):
        return None
    if re.search('vnd\\b|don vi(?: tinh)?\\s*:\\s*dong', s):
        return Decimal('0.000001')
    return None

def unit_anchors(text):
    """Index amounts in date-paired tables with an explicit monetary unit."""
    anchors = defaultdict(dict)
    for index, match in enumerate(re.finditer('<table\\b[^>]*>.*?</table>', text, re.I | re.S), 1):
        rows = html.fromstring(match[0]).xpath('.//tr')
        for head in rows[:4]:
            cells = [c.text_content() for c in head.xpath('./td|./th')]
            if len(cells) < 2:
                continue
            u1, u2 = [factor(norm(c)) for c in cells[-2:]]
            if u1 is None or u1 != u2 or (not all((re.search('20[12]\\d|cuoi nam|dau nam|nam nay|nam truoc', norm(c)) for c in cells[-2:]))):
                continue
            for row in rows:
                data = [c.text_content().strip() for c in row.xpath('./td|./th')]
                if len(data) < 3:
                    continue
                v = data[-2]
                if re.fullmatch('\\d{1,3}(?:[., ]\\d{3}){2,}', v):
                    anchors[v][u1] = (index, ' | '.join(cells[-2:]))
            break
    return anchors

def extract_ocr(archive, old, out, reference=None):
    base = load_workbook(old, read_only=True)
    old_rows = list(base.worksheets[0].values)
    catalog = {(r[0], r[3]): (r[1], r[2]) for r in list(base['Danh mục file'].values)[1:]}
    wb = Workbook()
    annual = wb.active
    annual.title = 'BCTC gốc'
    annual.append(['Mã', 'Năm', *fields])
    src = wb.create_sheet('Nguồn')
    src.append(['Mã', 'Năm', 'Chỉ tiêu', 'Triệu đồng', 'File', 'Bảng', 'Dòng', 'Nhãn', 'Số gốc', 'Cột kỳ', 'Căn cứ đơn vị', 'Hệ số', 'Phạm vi', 'Ngữ cảnh trước bảng', 'Kết luận'])
    missing = wb.create_sheet('Rà soát')
    missing.append(['Mã', 'Năm', 'Chỉ tiêu', 'Lý do'])
    dictionary = wb.create_sheet('Định nghĩa')
    dictionary.append(['Trường', 'Quy ước'])
    dictionary.append(['Phạm vi', 'Bảy chỉ tiêu theo danh mục BCTC nhóm cung cấp; xem ghi chú nguồn từng ô. Đơn vị triệu đồng. Số trích từ OCR, cần đối chiếu PDF.'])
    for k, (_, desc) in fields.items():
        dictionary.append([k, desc])
    comparative = defaultdict(list)
    extra = defaultdict(list)
    extra_scope = {}
    hits = defaultdict(list)
    reasons = defaultdict(Counter)
    docs = set()
    with zipfile.ZipFile(archive) as z:
        for path in z.namelist():
            if not path.lower().endswith('.md'):
                continue
            p = PurePosixPath(path)
            bank = p.parent.name.split()[-1]
            year, scope = catalog[bank, p.name]
            docs.add((bank, year))
            text = z.read(path).decode('utf-8-sig')
            end = 0
            cover = norm(re.sub('<[^>]+>', ' ', text[:10000]))
            single = 'BCTC riêng (ô được đánh dấu)' if re.search('[☑☒]\\s*bctc rieng\\s*\\(', cover) else 'Chưa xác minh hợp nhất'
            anchors = unit_anchors(text)
            body = norm(text)
            accounting = re.search('(?:bao cao tai chinh.{0,75}(?:duoc trinh bay|duoc lap va trinh bay) bang|cac so lieu.{0,50}duoc trinh bay bang) (?:don vi )?(trieu dong|dong viet nam|trieu vnd)', body)
            for tab, m in enumerate(re.finditer('<table\\b[^>]*>.*?</table>', text, re.I | re.S), 1):
                pre = re.sub('!\\[[^\\]]*\\]\\([^)]*\\)', '', text[end:m.start()])[-1600:]
                end = m.end()
                ctx = norm(pre)
                rows = [[' '.join(c.itertext()).strip() for c in r.xpath('./td|./th')] for r in html.fromstring(m[0]).xpath('.//tr')]
                content = norm(' '.join((' '.join(r) for r in rows)))
                local = re.findall('(?:bang can doi ke toan|bao cao tinh hinh tai chinh|bao cao ket qua (?:hoat dong )?kinh doanh)\\s+(hop nhat|rieng le|rieng)', ctx)
                consolidated = local[-1] == 'hop nhat' if local else scope == 'Hợp nhất'
                header = None
                for r in rows[:6]:
                    if len(r) < 2:
                        continue
                    now, prev = map(norm, r[-2:])
                    dated = str(year) in now and (str(year - 1) in prev or f'01/01/{year}' in prev) if year else False
                    relative = bool(re.search('so (?:du )?cuoi nam|nam nay', now) and re.search('so (?:du )?dau nam|nam truoc', prev))
                    if dated or relative:
                        header = r
                        break
                top = ' | '.join((' '.join(r) for r in rows[:3]))
                evidence = ' | '.join(header[-2:]) if header else ''
                if factor(norm(evidence)) is None:
                    evidence = top + ' ' + pre[-1500:]
                unit = factor(norm(evidence))
                if unit is None and accounting and (not re.search('ngoai tru|tru khi', norm(top))):
                    evidence = accounting[0]
                    unit = Decimal(1) if 'trieu' in accounting[1] else Decimal('0.000001')
                if unit is None and header:
                    corroboration = defaultdict(dict)
                    for row in rows:
                        if len(row) < 3:
                            continue
                        amount = row[-2].strip()
                        for scale, witness in anchors.get(amount, {}).items():
                            if witness[0] != tab:
                                corroboration[scale][amount] = witness
                    if len(corroboration) == 1:
                        scale, witnesses = next(iter(corroboration.items()))
                        if len(witnesses) >= 2:
                            unit = scale
                            evidence = 'Đối chiếu đơn vị qua số trùng: ' + ' / '.join((f'{num} bảng {ref[0]} ({ref[1]})' for num, ref in list(witnesses.items())[:3]))
                if unit is None and header and reference and year:
                    scales = defaultdict(dict)
                    for row in rows:
                        if len(row) < 3 or not re.fullmatch('\\d{1,3}(?:[., ]\\d{3})+', row[-1].strip()):
                            continue
                        for label in row[:-2]:
                            key = re.sub('^(?:[ivxl]+|\\d+)\\s*[.)-]\\s*', '', norm(label))
                            metric = next((k for k, (pat, _) in fields.items() if re.fullmatch(pat, key)), None)
                            expected = reference.get((bank, year - 1, metric))
                            if not expected:
                                continue
                            raw_prior = Decimal(re.sub('[^0-9]', '', row[-1]))
                            for scale in (Decimal(1), Decimal('0.000001')):
                                if abs(raw_prior * scale - Decimal(str(expected))) < Decimal('0.000001'):
                                    scales[scale][metric] = row[-1]
                    if len(scales) == 1:
                        scale, checks = next(iter(scales.items()))
                        if len(set(checks.values())) >= 2:
                            unit = scale
                            evidence = f'Đối chiếu số so sánh với BCTC {bank} {year - 1}: ' + str(checks)
                for i, row in enumerate(rows):
                    if len(row) < 3:
                        continue
                    for label in row[:-2]:
                        key = re.sub('^(?:[ivxl]+|\\d+)\\s*[.)-]\\s*', '', norm(label))
                        metric = next((k for k, (pat, _) in fields.items() if re.fullmatch(pat, key)), None)
                        if not metric:
                            continue
                        ident = (bank, year, metric)
                        reason = reasons[ident]
                        if scope == 'Cần kiểm tra năm':
                            reason['Cần xác nhận năm'] += 1
                            continue
                        supplemental = not consolidated
                        if supplemental:
                            reason['Cần xác nhận phạm vi'] += 1
                            if local and local[-1].startswith('rieng') and (scope == 'Có cả hai phạm vi, cần tách'):
                                continue
                        if not header:
                            reason['Cần xác định cột kỳ'] += 1
                            continue
                        if unit is None:
                            reason['Cần xác định đơn vị'] += 1
                            continue
                        markers = {'Tổng tài sản': ['tai san co dinh', 'tai san co khac', 'tien mat'], 'Tiền gửi khách hàng': ['no chinh phu', 'cac khoan no khac', 'tien gui va vay', 'phat hanh giay to co gia'], 'Cho vay khách hàng gộp': ['tien mat', 'chung khoan', 'tai san co dinh'], 'Tổng vốn chủ sở hữu': ['von dieu le', 'von cua to chuc tin dung', 'quy cua to chuc tin dung', 'von gop', 'loi nhuan chua phan phoi']}.get(metric, ['chi phi thue', 'thu nhap lai', 'loi nhuan truoc thue', 'lai/lo thuan'])
                        if not any((v in content for v in markers if v not in key)):
                            reason['Cần xác nhận loại bảng'] += 1
                            continue
                        if metric == 'Cho vay khách hàng gộp' and (not (i + 1 < len(rows) and 'du phong' in norm(' '.join(rows[i + 1])))):
                            reason['Cần tách cho vay gộp và ròng'] += 1
                            continue
                        raw = row[-2]
                        number = re.fullmatch('(?:\\d+|\\d{1,3}(?:[., ]\\d{3})+)', raw.strip().strip('()').lstrip('-'))
                        if not number:
                            reason['Số OCR chưa rõ'] += 1
                            continue
                        value = Decimal(re.sub('[^0-9]', '', raw)) * unit
                        if metric != 'Chi phí hoạt động' and ('(' in raw or '-' in raw):
                            value = -value
                        bucket = extra if supplemental else hits
                        if supplemental:
                            extra_scope[ident[:2]] = single
                        bucket[ident].append([float(value), path, tab, i + 1, label, raw, header[-2], evidence[:1500], float(unit), local[-1] if local else scope, pre[-700:]])
                        prior = row[-1].strip()
                        prior_col = norm(header[-1])
                        prior_year = year - 1
                        opening = metric in list(fields)[:4] and re.search('0?1[/.-]0?1[/.-]' + str(year), prior_col)
                        prev_date = str(prior_year) in prior_col and str(year) not in prior_col
                        relative_prior = 'nam truoc' in prior_col or (metric in list(fields)[:4] and 'dau nam' in prior_col)
                        if (prev_date or opening or relative_prior) and prior_year >= 2015 and re.fullmatch('\\(?-?(?:\\d+|\\d{1,3}(?:[., ]\\d{3})+)\\)?', prior):
                            magnitude = Decimal(re.sub('[^0-9]', '', prior)) * unit
                            if metric != 'Chi phí hoạt động' and ('(' in prior or '-' in prior):
                                magnitude = -magnitude
                            comparative[bank, prior_year, metric].append([float(magnitude), path, tab, i + 1, label, prior, header[-1], evidence[:1500], float(unit), local[-1] if local else single, pre[-700:]])
    if reference is None:
        reference = {}
        for key in set(hits) | set(extra):
            values = {r[0] for r in hits[key] or extra[key]}
            if len(values) == 1:
                reference[key] = values.pop()
        return run(archive, old, out, reference)
    origins = {}
    for key in set(hits) | set(extra) | set(comparative):
        if not hits[key] and extra[key]:
            hits[key] = extra[key]
            origins[key] = 'Cột năm báo cáo, theo danh mục nhóm'
        if not hits[key] and key[:2] in docs and comparative[key]:
            hits[key] = comparative[key]
            origins[key] = 'Cột so sánh trong BCTC năm sau (có thể trình bày lại)'
    gained = lost = changed = count = 0
    for original in old_rows[1:]:
        bank, year = original[:2]
        line = [bank, year]
        for metric in fields:
            ident = (bank, year, metric)
            found = hits[ident]
            numbers = {r[0] for r in found}
            value = next(iter(numbers)) if len(numbers) == 1 else None
            line.append(value)
            prior = original[old_rows[0].index(metric)]
            gained += value is not None and prior is None
            lost += value is None and prior is not None
            changed += value is not None and prior is not None and (abs(value - prior) > 1e-06)
            count += value is not None
            for r in found:
                src.append([*ident, *r, origins.get(ident, 'Cột năm báo cáo') if value is not None else 'Mâu thuẫn'])
            if value is None:
                why = 'Mâu thuẫn số liệu' if found else ' / '.join(reasons[ident]) or ('Chưa ghép được nhãn và dòng số' if (bank, year) in docs else 'Thiếu file trong ZIP')
                missing.append([*ident, why])
        annual.append(line)
    for ws in wb:
        ws.freeze_panes = 'C2'
        ws.auto_filter.ref = ws.dimensions
        for c in ws[1]:
            c.font = Font(bold=True, color='FFFFFF')
            c.fill = PatternFill('solid', fgColor='184D50')
            ws.column_dimensions[get_column_letter(c.column)].width = min(65, max(16, len(str(c.value)) + 6))
    wb.save(out)
    print(count, gained, lost, changed)

def supplement_ocr(archive, base, output):
    w = load_workbook(base)
    ws = w['BCTC gốc']
    src = w['Nguồn']
    old = w['Rà soát']
    h, *annual = ws.values
    rows = {t[:2]: i for i, t in enumerate(annual, 2)}
    with zipfile.ZipFile(archive) as z:
        files = {('ABB', 2016): 'Hà/ABB/2016.md',
         ('ABB', 2017): 'Hà/ABB/2017.md',
         ('ABB', 2018): 'Hà/ABB/2018.md',
         ('BID', 2025): 'Tấn/.md BID/MinerU_markdown_2025_2127759706603999232.md',
         ('BVB', 2018): 'Hà/BVB/2018.md',
         ('CTG', 2015): 'Tấn/.md CTG/2015.md',
         ('CTG', 2022): 'Tấn/.md CTG/2022.md',
         ('CTG', 2023): 'Tấn/.md CTG/2023.md',
         ('EIB', 2015): 'Minh/EIB/2015.md',
         ('EIB', 2016): 'Minh/EIB/2016.md',
         ('EIB', 2017): 'Minh/EIB/2017.md',
         ('EIB', 2018): 'Minh/EIB/2018.md',
         ('EIB', 2025): 'Minh/EIB/2025.md',
         ('HDB', 2016): 'Tấn/.md HDB/MinerU_markdown_2016_2127765014671872000.md',
         ('KLB', 2015): 'Hà/KLB/2015.md',
         ('KLB', 2016): 'Hà/KLB/2016.md',
         ('KLB', 2017): 'Hà/KLB/2017.md',
         ('KLB', 2018): 'Hà/KLB/2018.md',
         ('KLB', 2019): 'Hà/KLB/2019.md',
         ('KLB', 2020): 'Hà/KLB/2020.md',
         ('KLB', 2021): 'Hà/KLB/2021.md',
         ('KLB', 2022): 'Hà/KLB/2022.md',
         ('LPB', 2015): 'Minh/LPB/2015.md',
         ('LPB', 2016): 'Minh/LPB/2016.md',
         ('LPB', 2024): 'Minh/LPB/2024.md',
         ('LPB', 2025): 'Minh/LPB/2025.md',
         ('MSB', 2019): 'Minh/MSB/2019.md',
         ('MSB', 2020): 'Minh/MSB/2020.md',
         ('NAB', 2020): 'Minh/NAB/MinerU_markdown_NAB_(6)_2127783541713514496.md',
         ('OCB', 2025): 'Minh/OCB/MinerU_markdown_OCB_Baocaotaichinh_2025_Kiemtoan_Hopnhat_2127837787599491072.md',
         ('PGB', 2016): 'Hà/PGB/2016.md',
         ('PGB', 2017): 'Hà/PGB/2017.md',
         ('PGB', 2018): 'Hà/PGB/2018.md',
         ('PGB', 2025): 'Hà/PGB/2025.md',
         ('SGB', 2018): 'Hà/SGB/2018.md',
         ('SGB', 2019): 'Hà/SGB/2019.md',
         ('SGB', 2024): 'Hà/SGB/2024.md',
         ('SGB', 2025): 'Hà/SGB/2025.md',
         ('SSB', 2015): 'Minh/SSB/2015.md',
         ('SSB', 2018): 'Minh/SSB/2018.md',
         ('STB', 2015): 'Minh/STB/2015.md',
         ('STB', 2016): 'Minh/STB/2016.md',
         ('STB', 2018): 'Minh/STB/2018.md',
         ('STB', 2024): 'Minh/STB/2024.md',
         ('STB', 2025): 'Minh/STB/2025.md',
         ('TPB', 2016): 'Minh/TPB/2016.md',
         ('VAB', 2015): 'Hà/VAB/2015.md',
         ('VBB', 2016): 'Hà/VBB/2016.md',
         ('VCB', 2017): 'Tấn/.md VCB/MinerU_markdown_2017_2127724081251176448.md',
         ('VCB', 2018): 'Tấn/.md VCB/MinerU_markdown_2018_2127724107310149632.md',
         ('VIB', 2025): 'Minh/VIB/2025.md'}
        selection = {('ABB', 2016): ((1, 4, 23),),
         ('ABB', 2017): ((1, 4, 8),),
         ('ABB', 2018): ((1, 6, 8),),
         ('BID', 2025): ((3, 5, 25),),
         ('BVB', 2018): ((4, 4, 4),),
         ('CTG', 2015): ((6, 5, 4),),
         ('CTG', 2022): ((6, 6, 22),),
         ('CTG', 2023): ((6, 6, 22),),
         ('EIB', 2015): ((4, 8, 4),),
         ('EIB', 2016): ((4, 9, 4), (6, 10, 6)),
         ('EIB', 2017): ((6, 9, 6),),
         ('EIB', 2018): ((6, 5, 5),),
         ('EIB', 2025): ((6, 6, 22),),
         ('HDB', 2016): ((3, 3, 26),),
         ('KLB', 2015): ((1, 7, 7), (2, 6, 9)),
         ('KLB', 2016): ((1, 6, 7),),
         ('KLB', 2017): ((1, 3, 7),),
         ('KLB', 2018): ((1, 3, 7), (4, 5, 4), (5, 5, 14), (6, 6, 6)),
         ('KLB', 2019): ((3, 5, 16),),
         ('KLB', 2020): ((1, 5, 6), (3, 5, 16)),
         ('KLB', 2021): ((1, 4, 6), (3, 4, 16)),
         ('KLB', 2022): ((1, 5, 8), (3, 5, 18)),
         ('LPB', 2015): ((6, 4, 20),),
         ('LPB', 2016): ((6, 4, 20),),
         ('LPB', 2024): ((3, 2, 21),),
         ('LPB', 2025): ((3, 2, 20),),
         ('MSB', 2019): ((1, 3, 15),),
         ('MSB', 2020): ((1, 3, 16),),
         ('NAB', 2020): ((4, 4, 4),),
         ('OCB', 2025): ((0, 3, 25),),
         ('PGB', 2016): ((2, 3, 14), (1, 3, 55), (0, 3, 49)),
         ('PGB', 2017): ((2, 3, 14), (1, 3, 55), (0, 3, 49), (3, 3, 65)),
         ('PGB', 2018): ((2, 3, 14), (1, 3, 55), (0, 3, 49), (3, 3, 65)),
         ('PGB', 2025): ((3, 2, 20),),
         ('SGB', 2018): ((4, 6, 4), (5, 6, 15), (6, 6, 22)),
         ('SGB', 2019): ((4, 4, 4), (5, 4, 15), (6, 4, 22)),
         ('SGB', 2024): ((4, 4, 4), (5, 4, 15), (6, 4, 22), (3, 3, 2)),
         ('SGB', 2025): ((4, 5, 4), (5, 5, 15), (6, 5, 22), (3, 3, 2), (0, 2, 49), (1, 2, 55), (2, 2, 14)),
         ('SSB', 2015): ((6, 3, 15),),
         ('SSB', 2018): ((6, 5, 21),),
         ('STB', 2015): ((2, 4, 14),),
         ('STB', 2016): ((2, 4, 14),),
         ('STB', 2018): ((6, 6, 7),),
         ('STB', 2024): ((1, 7, 8), (6, 9, 7)),
         ('STB', 2025): ((1, 6, 8), (6, 9, 6)),
         ('TPB', 2016): ((3, 5, 22),),
         ('VAB', 2015): ((1, 3, 8),),
         ('VBB', 2016): ((3, 2, 17),),
         ('VCB', 2017): ((1, 5, 7),),
         ('VCB', 2018): ((1, 4, 44),),
         ('VIB', 2025): ((5, 7, 11),)}
        new = {}
        for (b, y), es in selection.items():
            n = files[b, y]
            s = z.read(n).decode()
            tabs = re.findall('<table.*?</table>', s, re.S)
            for k, t, i in es:
                cell = ws.cell(rows[b, y], 3 + k)
                assert cell.value == None, (b, y, k)
                rr = [[c.text_content() for c in r.xpath('./td|./th')] for r in html.fromstring(tabs[t - 1]).xpath('.//tr')]
                r = rr[i - 1]
                raw = r[-2]
                if (b, y, k) == ('STB', 2024, 6):
                    raw = r[-1]
                if (b, y, k) == ('VIB', 2025, 5):
                    raw = re.search('\\([\\d.]+\\)', raw)[0]
                assert re.fullmatch('\\(?[\\d., ]+\\)?', raw), (b, y, k, raw)
                mult = 1e-06 if b in ('VAB', 'OCB') or (b == 'PGB' and y <= 2018) else 1
                val = int(re.sub('\\D', '', raw)) * mult
                head = ' | '.join(rr[0])
                unit = 'VND' if mult != 1 else 'triệu đồng'
                memo = 'Rà trực tiếp dòng và cột năm báo cáo'
                if b == 'OCB' and k == 0:
                    memo = 'Đối chiếu tổng tài sản bằng tổng nợ phải trả và vốn chủ sở hữu'
                if b == 'STB' and k == 6 and (y == 2024):
                    memo += '; khớp cột 2024 của báo cáo 2025'
                src.append([b, y, h[k + 2], val, n, t, i, ' | '.join(r[:-2]), raw, head, unit, mult, 'Theo danh mục nhóm', ' | '.join(r), memo])
                cell.value = val
                new[b, y, h[k + 2]] = val
        for i in reversed(range(2, old.max_row + 1)):
            if tuple((old.cell(i, j).value for j in (1, 2, 3))) in new:
                old.delete_rows(i)
        for sh in (src, old):
            sh.auto_filter.ref = sh.dimensions
        w.save(output)

BASE_DIGEST = "d6f78251709d581ab66e32f9067ebbe74e59d60b2b7d501cc9921dbcc0da6de4"
FINAL_DIGEST = "c6eaadfab1a1bf71bc0c58375fe79c098b292f7882039274c8a1d3fd786f921f"
# Các dòng Tra cứu đã đối chiếu lại. Giữ nguyên cả nguồn và căn cứ.
TRACE_UPDATES = [
    (5420, ('LPB', 2015, 'Tiền gửi không kỳ hạn', 13461000, 'Nguồn làm tròn đến tỷ', 'https://www.lpbs.com.vn/upload/files/LPB%20-%20BAN%20CAO%20BACH%20%2011%202017.pdf', 'Bảng 4', 'Tiền gửi không kỳ hạn', 'Bản cáo bạch 11/2017, cột 31/12/2015. Nguồn làm tròn đến tỷ đồng. 13,461 tỷ × 1.000 ra triệu đồng.')),
    (5421, ('LPB', 2015, 'Nợ nhóm 3', 109000, 'Nguồn làm tròn đến tỷ', 'https://www.lpbs.com.vn/upload/files/LPB%20-%20BAN%20CAO%20BACH%20%2011%202017.pdf', 'Bảng 6', 'Nợ nhóm 3', 'Bản cáo bạch 11/2017, cột 31/12/2015. Nguồn làm tròn đến tỷ đồng. 109 tỷ × 1.000 ra triệu đồng.')),
    (5422, ('LPB', 2015, 'Nợ nhóm 4', 46000, 'Nguồn làm tròn đến tỷ', 'https://www.lpbs.com.vn/upload/files/LPB%20-%20BAN%20CAO%20BACH%20%2011%202017.pdf', 'Bảng 6', 'Nợ nhóm 4', 'Bản cáo bạch 11/2017, cột 31/12/2015. Nguồn làm tròn đến tỷ đồng. 46 tỷ × 1.000 ra triệu đồng.')),
    (5423, ('LPB', 2015, 'Nợ nhóm 5', 388000, 'Nguồn làm tròn đến tỷ', 'https://www.lpbs.com.vn/upload/files/LPB%20-%20BAN%20CAO%20BACH%20%2011%202017.pdf', 'Bảng 6', 'Nợ nhóm 5', 'Bản cáo bạch 11/2017, cột 31/12/2015. Nguồn làm tròn đến tỷ đồng. 388 tỷ × 1.000 ra triệu đồng.')),
    (5424, ('LPB', 2015, 'Tổng nợ xấu khách hàng (nhóm 3–5)', 543000, 'Nguồn làm tròn đến tỷ', 'https://www.lpbs.com.vn/upload/files/LPB%20-%20BAN%20CAO%20BACH%20%2011%202017.pdf', 'Bảng 6', 'Tổng nợ xấu khách hàng (nhóm 3–5)', 'Bản cáo bạch 11/2017, cột 31/12/2015. Nguồn làm tròn đến tỷ đồng. 543 tỷ × 1.000 ra triệu đồng. Tổng ba nhóm đã làm tròn (109 + 46 + 388).')),
    (5425, ('OCB', 2015, 'Tiền gửi không kỳ hạn', 3856140.328061, 'Đối chiếu PDF', 'https://www.vietcombank.com.vn/upload/2018/03/20/8.Baocaotaichinhnam2015daKTcuaOCB.pdf', 'Thuyết minh 20', 'Tiền gửi không kỳ hạn', 'Cột 31/12/2015, số đồng chia cho 1.000.000. Tiền gửi không kỳ hạn')),
    (5426, ('OCB', 2015, 'Nợ nhóm 3', 92258.606406, 'Đối chiếu PDF', 'https://www.vietcombank.com.vn/upload/2018/03/20/8.Baocaotaichinhnam2015daKTcuaOCB.pdf', 'Phân loại nợ vay, trang PDF 24', 'Nợ nhóm 3', 'Cột 31/12/2015, số đồng chia cho 1.000.000. Nợ nhóm 3')),
    (5427, ('OCB', 2015, 'Nợ nhóm 4', 74855.650984, 'Đối chiếu PDF', 'https://www.vietcombank.com.vn/upload/2018/03/20/8.Baocaotaichinhnam2015daKTcuaOCB.pdf', 'Phân loại nợ vay, trang PDF 24', 'Nợ nhóm 4', 'Cột 31/12/2015, số đồng chia cho 1.000.000. Nợ nhóm 4')),
    (5428, ('OCB', 2015, 'Nợ nhóm 5', 474587.788382, 'Đối chiếu PDF', 'https://www.vietcombank.com.vn/upload/2018/03/20/8.Baocaotaichinhnam2015daKTcuaOCB.pdf', 'Phân loại nợ vay, trang PDF 24', 'Nợ nhóm 5', 'Cột 31/12/2015, số đồng chia cho 1.000.000. Nợ nhóm 5')),
    (5429, ('OCB', 2015, 'Tổng nợ xấu khách hàng (nhóm 3–5)', 641702.045772, 'Tính từ PDF', 'https://www.vietcombank.com.vn/upload/2018/03/20/8.Baocaotaichinhnam2015daKTcuaOCB.pdf', 'Phân loại nợ vay, trang PDF 24', 'Tổng nợ xấu khách hàng (nhóm 3–5)', 'Cột 31/12/2015, số đồng chia cho 1.000.000. Tổng ba nhóm 3–5.')),
    (5433, ('NVB', 2015, 'Dự phòng cho vay khách hàng', 209410.792072, 'Đối chiếu PDF', 'NVB/2015.pdf', 'Trang PDF 26', 'Dự phòng cho vay khách hàng', 'Dự phòng rủi ro cho vay khách hàng 209.410.792.072 đồng / 1.000.000.')),
    (5434, ('NVB', 2017, 'Dự phòng cho vay khách hàng', 359247, 'Đối chiếu PDF', 'NVB/2017.pdf', 'Trang PDF 28', 'Dự phòng cho vay khách hàng', 'Dự phòng rủi ro cho vay khách hàng 359.247 triệu đồng.')),
    (5436, ('NVB', 2018, 'Tiền gửi không kỳ hạn', 4020291, 'Đối chiếu PDF', 'NVB/2019.pdf', 'Trang PDF 35', 'Tiền gửi không kỳ hạn', 'Tiền, vàng gửi không kỳ hạn của khách hàng, cột đầu năm 2019, triệu đồng.')),
    (5437, ('NVB', 2024, 'Lãi thuần dịch vụ', 74968, 'Đối chiếu PDF', 'NVB/2024.pdf', 'Trang PDF 13', 'Lãi thuần dịch vụ', 'Lãi/lỗ thuần từ hoạt động dịch vụ, năm 2024, triệu đồng.')),
    (5438, ('ABB', 2024, 'Tiền gửi không kỳ hạn', 10996000, 'Tính từ PDF', 'ABB/2024.pdf', 'Trang PDF 56', 'Tiền gửi không kỳ hạn', 'Thuyết minh 20. Cộng tiền gửi và tiết kiệm không kỳ hạn bằng VND và ngoại tệ: 10.118.614 + 877.295 + 23 + 68 triệu đồng.')),
    (5439, ('VBB', 2015, 'Tổng tài sản', None, 'Không có BCTC năm', None, None, None, 'Để trống theo quy ước của bộ dữ liệu vì thiếu BCTC VBB năm 2015.')),
    (5440, ('VBB', 2015, 'Tiền gửi khách hàng', None, 'Không có BCTC năm', None, None, None, 'Để trống theo quy ước của bộ dữ liệu vì thiếu BCTC VBB năm 2015.')),
    (5441, ('VBB', 2015, 'Cho vay khách hàng gộp', None, 'Không có BCTC năm', None, None, None, 'Để trống theo quy ước của bộ dữ liệu vì thiếu BCTC VBB năm 2015.')),
    (5442, ('VBB', 2015, 'Tổng vốn chủ sở hữu', None, 'Không có BCTC năm', None, None, None, 'Để trống theo quy ước của bộ dữ liệu vì thiếu BCTC VBB năm 2015.')),
    (5443, ('VBB', 2015, 'Thu nhập lãi thuần', None, 'Không có BCTC năm', None, None, None, 'Để trống theo quy ước của bộ dữ liệu vì thiếu BCTC VBB năm 2015.')),
    (5444, ('VBB', 2015, 'Chi phí hoạt động', None, 'Không có BCTC năm', None, None, None, 'Để trống theo quy ước của bộ dữ liệu vì thiếu BCTC VBB năm 2015.')),
    (5445, ('VBB', 2015, 'Lợi nhuận sau thuế', None, 'Không có BCTC năm', None, None, None, 'Để trống theo quy ước của bộ dữ liệu vì thiếu BCTC VBB năm 2015.')),
    (5446, ('VBB', 2015, 'Tổng thu nhập hoạt động', None, 'Không có BCTC năm', None, None, None, 'Để trống theo quy ước của bộ dữ liệu vì thiếu BCTC VBB năm 2015.')),
    (5447, ('VBB', 2015, 'LN trước dự phòng tín dụng', None, 'Không có BCTC năm', None, None, None, 'Để trống theo quy ước của bộ dữ liệu vì thiếu BCTC VBB năm 2015.')),
    (5448, ('VBB', 2015, 'Lợi nhuận trước thuế', None, 'Không có BCTC năm', None, None, None, 'Để trống theo quy ước của bộ dữ liệu vì thiếu BCTC VBB năm 2015.')),
    (5449, ('VBB', 2015, 'Lãi thuần dịch vụ', None, 'Không có BCTC năm', None, None, None, 'Để trống theo quy ước của bộ dữ liệu vì thiếu BCTC VBB năm 2015.')),
    (5450, ('VBB', 2015, 'Dự phòng cho vay khách hàng', None, 'Không có BCTC năm', None, None, None, 'Để trống theo quy ước của bộ dữ liệu vì thiếu BCTC VBB năm 2015.')),
    (5451, ('VBB', 2015, 'Tiền gửi không kỳ hạn', None, 'Không có BCTC năm', None, None, None, 'Để trống theo quy ước của bộ dữ liệu vì thiếu BCTC VBB năm 2015.')),
    (5452, ('VBB', 2015, 'Nợ nhóm 3', None, 'Không có BCTC năm', None, None, None, 'Để trống theo quy ước của bộ dữ liệu vì thiếu BCTC VBB năm 2015.')),
    (5453, ('VBB', 2015, 'Nợ nhóm 4', None, 'Không có BCTC năm', None, None, None, 'Để trống theo quy ước của bộ dữ liệu vì thiếu BCTC VBB năm 2015.')),
    (5454, ('VBB', 2015, 'Nợ nhóm 5', None, 'Không có BCTC năm', None, None, None, 'Để trống theo quy ước của bộ dữ liệu vì thiếu BCTC VBB năm 2015.')),
    (5455, ('VBB', 2015, 'Tổng nợ xấu khách hàng (nhóm 3–5)', None, 'Không có BCTC năm', None, None, None, 'Để trống theo quy ước của bộ dữ liệu vì thiếu BCTC VBB năm 2015.')),
    (5457, ('VBB', 2016, 'Lợi nhuận trước thuế', 69637, 'Đối chiếu PDF', 'VBB/2016.pdf', 'Trang PDF 6', 'Lợi nhuận trước thuế', 'Cột năm nay, tổng lợi nhuận trước thuế, triệu đồng.')),
    (5459, ('VAB', 2015, 'Lãi thuần dịch vụ', -4021.753747, 'Đối chiếu PDF', 'VAB/2015.pdf', 'Trang PDF 10', 'Lãi thuần dịch vụ', 'Lỗ thuần dịch vụ (4.021.753.747) đồng / 1.000.000.')),
    (5460, ('VAB', 2015, 'Nợ nhóm 3', 9736.187288, 'Đối chiếu PDF', 'VAB/2015.pdf', 'Trang PDF 42', 'Nợ nhóm 3', 'Thuyết minh 9, phân tích chất lượng dư nợ cho vay, cột 31/12/2015. Chia số đồng cho 1.000.000.')),
    (5461, ('VAB', 2015, 'Nợ nhóm 4', 71959.903858, 'Đối chiếu PDF', 'VAB/2015.pdf', 'Trang PDF 42', 'Nợ nhóm 4', 'Thuyết minh 9, phân tích chất lượng dư nợ cho vay, cột 31/12/2015. Chia số đồng cho 1.000.000.')),
    (5462, ('VAB', 2015, 'Nợ nhóm 5', 377084.396022, 'Đối chiếu PDF', 'VAB/2015.pdf', 'Trang PDF 42', 'Nợ nhóm 5', 'Thuyết minh 9, phân tích chất lượng dư nợ cho vay, cột 31/12/2015. Chia số đồng cho 1.000.000.')),
    (5463, ('VAB', 2015, 'Tổng nợ xấu khách hàng (nhóm 3–5)', 458780.487168, 'Tính từ PDF', 'VAB/2015.pdf', 'Trang PDF 42', 'Tổng nợ xấu khách hàng (nhóm 3–5)', 'Thuyết minh 9, phân tích chất lượng dư nợ cho vay, cột 31/12/2015. Chia số đồng cho 1.000.000. Cộng nhóm 3, 4, 5.')),
    (5465, ('VAB', 2018, 'Tiền gửi không kỳ hạn', None, 'Còn trống', 'VAB/2018.pdf và VAB/2019.pdf', 'V.13 (2018), V.15 (2019)', None, 'Cột 31/12/2018 và đầu năm 2019 xác nhận tổng tiền gửi 41.367.098.156.574 đồng. BCTC riêng 2018 có 2.226.191.382.845 đồng không kỳ hạn nhưng tổng tiền gửi riêng chênh đúng số dư công ty con 50.682.144.668 đồng. Chưa xác định phần không kỳ hạn bị loại khi hợp nhất. Nguồn riêng: https://vietabank.com.vn/Uploads/Download/Investors/BAO%20CAO%20TAI%20CHINH%20KIEM%20TOAN%20RIENG%20LE_2018-compressed.pdf')),
    (5466, ('VAB', 2018, 'Nợ nhóm 3', None, 'Còn trống', None, None, None, 'Chưa xác minh được từ các bản đã rà. Cần thuyết minh phân loại dư nợ cho vay khách hàng theo nhóm nợ tại 31/12/2018 (hoặc cột đầu năm 2019).')),
    (5467, ('VAB', 2018, 'Nợ nhóm 4', None, 'Còn trống', None, None, None, 'Chưa xác minh được từ các bản đã rà. Cần thuyết minh phân loại dư nợ cho vay khách hàng theo nhóm nợ tại 31/12/2018 (hoặc cột đầu năm 2019).')),
    (5468, ('VAB', 2018, 'Nợ nhóm 5', None, 'Còn trống', None, None, None, 'Chưa xác minh được từ các bản đã rà. Cần thuyết minh phân loại dư nợ cho vay khách hàng theo nhóm nợ tại 31/12/2018 (hoặc cột đầu năm 2019).')),
    (5469, ('VAB', 2018, 'Tổng nợ xấu khách hàng (nhóm 3–5)', 520000, 'Nguồn làm tròn đến tỷ', 'VietABank_Baocaothuongnien_2018.pdf', 'Trang PDF 18 — Một số chỉ tiêu tài chính', 'Nợ xấu', 'Dòng Nợ xấu, cột năm 2018. Số tổng công bố trực tiếp, làm tròn đến tỷ đồng: 520 tỷ × 1.000 = 520,000 triệu đồng.')),
    (5470, ('VAB', 2019, 'Tiền gửi không kỳ hạn', None, 'Còn trống', 'VAB/2019.pdf và VAB/2020.pdf', 'V.15 (2019), V.13 (2020)', None, 'Tổng tiền gửi 47.428.710.471.366 đồng tại 31/12/2019. Bản PDF và OCR đã rà chỉ có tổng. Cột so sánh của thuyết minh 2021 là 31/12/2020.')),
    (5471, ('VAB', 2019, 'Nợ nhóm 3', None, 'Còn trống', None, None, None, 'Chưa xác minh được từ các bản đã rà. Cần thuyết minh phân loại dư nợ cho vay khách hàng theo nhóm nợ tại 31/12/2019 (hoặc cột đầu năm 2020).')),
    (5472, ('VAB', 2019, 'Nợ nhóm 4', None, 'Còn trống', None, None, None, 'Chưa xác minh được từ các bản đã rà. Cần thuyết minh phân loại dư nợ cho vay khách hàng theo nhóm nợ tại 31/12/2019 (hoặc cột đầu năm 2020).')),
    (5473, ('VAB', 2019, 'Nợ nhóm 5', None, 'Còn trống', None, None, None, 'Chưa xác minh được từ các bản đã rà. Cần thuyết minh phân loại dư nợ cho vay khách hàng theo nhóm nợ tại 31/12/2019 (hoặc cột đầu năm 2020).')),
    (5474, ('VAB', 2019, 'Tổng nợ xấu khách hàng (nhóm 3–5)', 504700, 'Nguồn thứ cấp, số làm tròn', 'https://thuonghieucongluan.com.vn/thuong-hieu-vietabank-va-hanh-trinh-toi-b2-trien-vong-phat-trien-on-dinh-a207271.html', 'Cuối năm 2019', 'Nợ xấu VietABank', 'Thương hiệu và Công luận dẫn số cuối 2019 là 504,7 tỷ đồng. Quy đổi sang triệu đồng: 504.700. Nguồn thứ cấp làm tròn đến 0,1 tỷ đồng. Tỷ lệ trên dư nợ cho vay làm tròn là 1,18%, khớp BCTN 2019 trang PDF 15. Chưa xác minh số tuyệt đối bằng thuyết minh gốc.')),
    (5475, ('VAB', 2020, 'Tiền gửi không kỳ hạn', 2395939.738749, 'Đối chiếu PDF', 'VAB/2021.pdf', 'Trang PDF 33', 'Tiền gửi không kỳ hạn', 'Tiền, vàng gửi không kỳ hạn của khách hàng tại 31/12/2020, số đồng / 1.000.000.')),
    (5476, ('VAB', 2021, 'Tiền gửi không kỳ hạn', 7965921.536741, 'Đối chiếu PDF', 'VAB/2021.pdf', 'Trang PDF 33', 'Tiền gửi không kỳ hạn', 'Tiền, vàng gửi không kỳ hạn của khách hàng tại 31/12/2021, số đồng / 1.000.000.')),
    (5482, ('BVB', 2017, 'Tiền gửi không kỳ hạn', None, 'Còn trống', 'BVB/2017.pdf và BVB/2018.pdf', 'V.15 (2017), 18 (2018)', None, 'Tổng tiền gửi 27.022.524 triệu đồng cuối 2017 cũng xuất hiện ở cột đầu năm 2018. Hai bản PDF không có bảng chia theo kỳ hạn. Thuyết minh 2019 chỉ có cột so sánh cuối 2018.')),
    (5483, ('BVB', 2017, 'Nợ nhóm 3', None, 'Còn trống', None, None, None, 'Chưa xác minh được từ các bản đã rà. Cần thuyết minh phân loại dư nợ cho vay khách hàng theo nhóm nợ tại 31/12/2017 (hoặc cột đầu năm 2018).')),
    (5484, ('BVB', 2017, 'Nợ nhóm 4', None, 'Còn trống', None, None, None, 'Chưa xác minh được từ các bản đã rà. Cần thuyết minh phân loại dư nợ cho vay khách hàng theo nhóm nợ tại 31/12/2017 (hoặc cột đầu năm 2018).')),
    (5485, ('BVB', 2017, 'Nợ nhóm 5', None, 'Còn trống', None, None, None, 'Chưa xác minh được từ các bản đã rà. Cần thuyết minh phân loại dư nợ cho vay khách hàng theo nhóm nợ tại 31/12/2017 (hoặc cột đầu năm 2018).')),
    (5486, ('BVB', 2017, 'Tổng nợ xấu khách hàng (nhóm 3–5)', 456000, 'Nguồn làm tròn đến tỷ', 'VietCapitalBank_Baocaothuongnien_2017.pdf', 'Trang PDF 6 — Tình hình tài chính, mục 6. Chất lượng tín dụng', 'Nợ xấu', 'Dòng Nợ xấu, cột năm 2017. Số tổng công bố trực tiếp, làm tròn đến tỷ đồng: 456 tỷ × 1.000 = 456,000 triệu đồng.')),
    (5487, ('BVB', 2018, 'Nợ nhóm 3', 89628, 'Đối chiếu PDF', 'BVB/2019.pdf', 'Trang PDF 36', 'Nợ nhóm 3', 'Phân tích dư nợ cho vay khách hàng theo nhóm nợ. Cột so sánh 31/12/2018, triệu đồng.')),
    (5488, ('BVB', 2018, 'Nợ nhóm 4', 239189, 'Đối chiếu PDF', 'BVB/2019.pdf', 'Trang PDF 36', 'Nợ nhóm 4', 'Phân tích dư nợ cho vay khách hàng theo nhóm nợ. Cột so sánh 31/12/2018, triệu đồng.')),
    (5489, ('BVB', 2018, 'Nợ nhóm 5', 282156, 'Đối chiếu PDF', 'BVB/2019.pdf', 'Trang PDF 36', 'Nợ nhóm 5', 'Phân tích dư nợ cho vay khách hàng theo nhóm nợ. Cột so sánh 31/12/2018, triệu đồng.')),
    (5490, ('BVB', 2018, 'Tổng nợ xấu khách hàng (nhóm 3–5)', 610973, 'Tính từ PDF', 'BVB/2019.pdf', 'Trang PDF 36', 'Tổng nợ xấu khách hàng (nhóm 3–5)', 'Phân tích dư nợ cho vay khách hàng theo nhóm nợ. Cột so sánh 31/12/2018, triệu đồng. Tổng ba nhóm 89.628 + 239.189 + 282.156.')),
    (5491, ('BVB', 2022, 'Tổng thu nhập hoạt động', 1917238, 'Tính từ PDF', 'BVB/2022.pdf', 'Trang PDF 10', 'Tổng thu nhập hoạt động', 'Lợi nhuận trước dự phòng 680.400 + chi phí hoạt động 1.236.838 = 1.917.238 triệu đồng.')),
    (5494, ('SGB', 2020, 'Lãi thuần dịch vụ', 37571, 'Đối chiếu PDF', 'SGB/2020.pdf', 'Trang PDF 11', 'Lãi thuần dịch vụ', 'Lãi/lỗ thuần từ hoạt động dịch vụ, năm 2020, triệu đồng.')),
]

# Tọa độ sau khi bỏ ba cột nhóm nợ.
VALUE_UPDATES = [
    (145, 15, 13461000),
    (145, 16, 543000),
    (167, 15, 3856140.328061),
    (167, 16, 641702.045772),
    (200, 14, 209410.792072),
    (202, 14, 359247),
    (203, 15, 4020291),
    (209, 13, 74968),
    (220, 15, 10996000),
    (234, 12, 69637),
    (244, 13, -4021.753747),
    (244, 16, 458780.487168),
    (247, 16, 520000),
    (248, 16, 504700),
    (249, 15, 2395939.738749),
    (250, 15, 7965921.536741),
    (279, 16, 456000),
    (280, 16, 610973),
    (284, 10, 1917238),
    (293, 13, 37571),
]


FINAL_COMMENTS = {
    'O145': ('Nguồn làm tròn đến tỷ. https://www.lpbs.com.vn/upload/files/LPB%20-%20BAN%20CAO%20BACH%20%2011%202017.pdf — Bảng 4. Bản cáo bạch 11/2017, cột 31/12/2015. Nguồn làm tròn đến tỷ đồng. 13,461 tỷ × 1.000 ra triệu đồng.', 'Đối chiếu BCTC'),
    'P145': ('Nguồn làm tròn đến tỷ. https://www.lpbs.com.vn/upload/files/LPB%20-%20BAN%20CAO%20BACH%20%2011%202017.pdf — Bảng 6. Bản cáo bạch 11/2017, cột 31/12/2015. Nguồn làm tròn đến tỷ đồng. 543 tỷ × 1.000 ra triệu đồng. Tổng ba nhóm đã làm tròn (109 + 46 + 388).', 'Đối chiếu BCTC'),
    'O167': ('Đối chiếu PDF. https://www.vietcombank.com.vn/upload/2018/03/20/8.Baocaotaichinhnam2015daKTcuaOCB.pdf — Thuyết minh 20. Cột 31/12/2015, số đồng chia cho 1.000.000. Tiền gửi không kỳ hạn', 'Đối chiếu BCTC'),
    'P167': ('Tính từ PDF. https://www.vietcombank.com.vn/upload/2018/03/20/8.Baocaotaichinhnam2015daKTcuaOCB.pdf — Phân loại nợ vay, trang PDF 24. Cột 31/12/2015, số đồng chia cho 1.000.000. Tổng ba nhóm 3–5.', 'Đối chiếu BCTC'),
    'N200': ('Đối chiếu PDF. NVB/2015.pdf — Trang PDF 26. Dự phòng rủi ro cho vay khách hàng 209.410.792.072 đồng / 1.000.000.', 'Đối chiếu BCTC'),
    'N202': ('Đối chiếu PDF. NVB/2017.pdf — Trang PDF 28. Dự phòng rủi ro cho vay khách hàng 359.247 triệu đồng.', 'Đối chiếu BCTC'),
    'O203': ('Đối chiếu PDF. NVB/2019.pdf — Trang PDF 35. Tiền, vàng gửi không kỳ hạn của khách hàng, cột đầu năm 2019, triệu đồng.', 'Đối chiếu BCTC'),
    'M209': ('Đối chiếu PDF. NVB/2024.pdf — Trang PDF 13. Lãi/lỗ thuần từ hoạt động dịch vụ, năm 2024, triệu đồng.', 'Đối chiếu BCTC'),
    'O220': ('Tính từ PDF. ABB/2024.pdf — Trang PDF 56. Thuyết minh 20. Cộng tiền gửi và tiết kiệm không kỳ hạn bằng VND và ngoại tệ: 10.118.614 + 877.295 + 23 + 68 triệu đồng.', 'Đối chiếu BCTC'),
    'L234': ('Đối chiếu PDF. VBB/2016.pdf — Trang PDF 6. Cột năm nay, tổng lợi nhuận trước thuế, triệu đồng.', 'Đối chiếu BCTC'),
    'M244': ('Đối chiếu PDF. VAB/2015.pdf — Trang PDF 10. Lỗ thuần dịch vụ (4.021.753.747) đồng / 1.000.000.', 'Đối chiếu BCTC'),
    'P244': ('Tính từ PDF. VAB/2015.pdf — Trang PDF 42. Thuyết minh 9, phân tích chất lượng dư nợ cho vay, cột 31/12/2015. Chia số đồng cho 1.000.000. Cộng nhóm 3, 4, 5.', 'Đối chiếu BCTC'),
    'P247': ('VietABank_Baocaothuongnien_2018.pdf, trang 18. Dòng Nợ xấu, cột năm 2018. Số tổng công bố trực tiếp, làm tròn đến tỷ đồng: 520 tỷ × 1.000 = 520,000 triệu đồng.', 'Đối chiếu BCTC'),
    'P248': ('Thương hiệu và Công luận dẫn số cuối 2019 là 504,7 tỷ đồng. Quy đổi sang triệu đồng: 504.700. Nguồn thứ cấp làm tròn đến 0,1 tỷ đồng. Tỷ lệ trên dư nợ cho vay làm tròn là 1,18%, khớp BCTN 2019 trang PDF 15. Chưa xác minh số tuyệt đối bằng thuyết minh gốc. https://thuonghieucongluan.com.vn/thuong-hieu-vietabank-va-hanh-trinh-toi-b2-trien-vong-phat-trien-on-dinh-a207271.html', 'Đối chiếu BCTC'),
    'O249': ('Đối chiếu PDF. VAB/2021.pdf — Trang PDF 33. Tiền, vàng gửi không kỳ hạn của khách hàng tại 31/12/2020, số đồng / 1.000.000.', 'Đối chiếu BCTC'),
    'O250': ('Đối chiếu PDF. VAB/2021.pdf — Trang PDF 33. Tiền, vàng gửi không kỳ hạn của khách hàng tại 31/12/2021, số đồng / 1.000.000.', 'Đối chiếu BCTC'),
    'P279': ('VietCapitalBank_Baocaothuongnien_2017.pdf, trang 6. Dòng Nợ xấu, cột năm 2017. Số tổng công bố trực tiếp, làm tròn đến tỷ đồng: 456 tỷ × 1.000 = 456,000 triệu đồng.', 'Đối chiếu BCTC'),
    'P280': ('Tính từ PDF. BVB/2019.pdf — Trang PDF 36. Phân tích dư nợ cho vay khách hàng theo nhóm nợ. Cột so sánh 31/12/2018, triệu đồng. Tổng ba nhóm 89.628 + 239.189 + 282.156.', 'Đối chiếu BCTC'),
    'J284': ('Tính từ PDF. BVB/2022.pdf — Trang PDF 10. Lợi nhuận trước dự phòng 680.400 + chi phí hoạt động 1.236.838 = 1.917.238 triệu đồng.', 'Đối chiếu BCTC'),
    'M293': ('Đối chiếu PDF. SGB/2020.pdf — Trang PDF 11. Lãi/lỗ thuần từ hoạt động dịch vụ, năm 2020, triệu đồng.', 'Đối chiếu BCTC'),
}


def content_digest(book):
    """Kiểm tra dữ liệu và thứ tự dòng trước khi áp dụng tọa độ đã rà."""
    digest = hashlib.sha256()
    for sheet in book:
        for row in sheet.values:
            record = json.dumps(row, ensure_ascii=False) + "\n"
            digest.update(record.encode("utf-8"))
    return digest.hexdigest()


def finalize_report(source, output):
    book = load_workbook(source)
    version = content_digest(book)
    if version == BASE_DIGEST:
        sheet = book["BCTC"]
        sheet.delete_cols(16, 3)
        for row, column, value in VALUE_UPDATES:
            sheet.cell(row, column).value = value
        for row, values in TRACE_UPDATES:
            for column, value in enumerate(values, 1):
                book["Tra cứu"].cell(row, column).value = value
        for cells in sheet.iter_rows():
            for cell in cells:
                if cell.comment:
                    cell.comment = None
        for coordinate, (note, author) in FINAL_COMMENTS.items():
            sheet[coordinate].comment = Comment(note, author)
        sheet.auto_filter.ref = sheet.dimensions
    if content_digest(book) != FINAL_DIGEST:
        raise ValueError("Dữ liệu khác hai phiên bản đã rà. Kiểm tra file đầu vào.")
    book.save(output)
    book.close()
    check = load_workbook(output, read_only=True)
    try:
        if content_digest(check) != FINAL_DIGEST:
            raise ValueError("Nội dung sau khi lưu khác bản chốt.")
    finally:
        check.close()


def correct_final_report(source, output, evidence):
    """Run the existing release step, validate old values, then write audited corrections."""
    from bank_valuation import make_financials
    from financial_indicators import save_corrected_workbook

    baseline = output.parent / "ban_chot_truoc_hieu_chinh.xlsx"
    finalize_report(source, baseline)
    make_financials(baseline, evidence)
    save_corrected_workbook(baseline, output, evidence)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    release = commands.add_parser("chot", help="Xuất workbook BCTC đã chốt")
    release.add_argument("source", type=Path)
    correction = commands.add_parser("hieu-chinh", help="Chạy bước chốt cũ rồi áp bảng hiệu chỉnh BCTC")
    correction.add_argument("source", type=Path)
    correction.add_argument("--evidence", type=Path, default=Path(__file__).resolve().parent / "inputs")
    legacy = commands.add_parser("ocr", help="Trích và bổ sung 7 chỉ tiêu OCR ban đầu")
    legacy.add_argument("archive", type=Path)
    legacy.add_argument("catalog", type=Path)
    legacy.add_argument("--ocb-2015", type=Path, help="File Markdown OCB 2015 bổ sung")
    for command in (release, correction, legacy):
        command.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("File đầu ra đã tồn tại. Hãy chọn tên mới.")
    with TemporaryDirectory(dir=args.output.parent) as temp:
        folder = Path(temp)
        result = folder / "result.xlsx"
        if args.command == "chot":
            finalize_report(args.source, result)
        elif args.command == "hieu-chinh":
            correct_final_report(args.source, result, args.evidence)
        else:
            archive, catalog = args.archive, args.catalog
            if args.ocb_2015:
                from shutil import copyfile
                archive = folder / "ocr.zip"
                copyfile(args.archive, archive)
                with zipfile.ZipFile(archive, "a", zipfile.ZIP_DEFLATED) as bundle:
                    bundle.write(args.ocb_2015, "Minh/OCB/" + args.ocb_2015.name)
                book = load_workbook(catalog)
                book["Danh mục file"].append(["OCB", 2015, "Chưa rõ phạm vi", args.ocb_2015.name])
                catalog = folder / "catalog.xlsx"
                book.save(catalog)
                book.close()
            extracted = folder / "extracted.xlsx"
            extract_ocr(archive, catalog, extracted)
            supplement_ocr(archive, extracted, result)
        os.link(result, args.output)
    print(f"Đã xuất {args.output}")


if __name__ == "__main__":
    main()
