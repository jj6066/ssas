from __future__ import annotations

import re
from collections import OrderedDict
from pathlib import Path
from typing import Iterable

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


OUT = Path(__file__).resolve().parent
FONT = "Noto Sans CJK TC"
BLUE = "2E74B5"
DARK_BLUE = "1F4D78"
INK = "172B4D"
MUTED = "5E6C84"
PALE = "E8EEF5"
LIGHT = "F4F6F9"
GOLD = "B7791F"
WHITE = "FFFFFF"
DOCUMENT_VERSION = "2.0"
DOCUMENT_DATE = "2026-09-10"
MIGRATION_RANGE = "001–033"


def set_cell_fill(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = tc_pr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        tc_pr.append(shd)
    shd.set(qn("w:fill"), fill)


def set_cell_width(cell, dxa: int) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_w = tc_pr.find(qn("w:tcW"))
    if tc_w is None:
        tc_w = OxmlElement("w:tcW")
        tc_pr.append(tc_w)
    tc_w.set(qn("w:w"), str(dxa))
    tc_w.set(qn("w:type"), "dxa")


def set_table_geometry(table, widths: list[int]) -> None:
    table.autofit = False
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl_pr = table._tbl.tblPr
    tbl_w = tbl_pr.find(qn("w:tblW"))
    if tbl_w is None:
        tbl_w = OxmlElement("w:tblW")
        tbl_pr.append(tbl_w)
    tbl_w.set(qn("w:w"), str(sum(widths)))
    tbl_w.set(qn("w:type"), "dxa")
    tbl_ind = tbl_pr.find(qn("w:tblInd"))
    if tbl_ind is None:
        tbl_ind = OxmlElement("w:tblInd")
        tbl_pr.append(tbl_ind)
    tbl_ind.set(qn("w:w"), "120")
    tbl_ind.set(qn("w:type"), "dxa")
    grid = table._tbl.tblGrid
    for child in list(grid):
        grid.remove(child)
    for width in widths:
        col = OxmlElement("w:gridCol")
        col.set(qn("w:w"), str(width))
        grid.append(col)
    for row in table.rows:
        for idx, cell in enumerate(row.cells):
            set_cell_width(cell, widths[idx])
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            tc_pr = cell._tc.get_or_add_tcPr()
            mar = tc_pr.find(qn("w:tcMar"))
            if mar is None:
                mar = OxmlElement("w:tcMar")
                tc_pr.append(mar)
            for side, value in (("top", 80), ("bottom", 80), ("start", 120), ("end", 120)):
                node = mar.find(qn(f"w:{side}"))
                if node is None:
                    node = OxmlElement(f"w:{side}")
                    mar.append(node)
                node.set(qn("w:w"), str(value))
                node.set(qn("w:type"), "dxa")


def style_run(run, *, size=None, bold=None, color=None, italic=None) -> None:
    run.font.name = FONT
    run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), FONT)
    run._element.get_or_add_rPr().rFonts.set(qn("w:ascii"), FONT)
    run._element.get_or_add_rPr().rFonts.set(qn("w:hAnsi"), FONT)
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic
    if color:
        run.font.color.rgb = RGBColor.from_string(color)


def field(paragraph, code: str) -> None:
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = code
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    text = OxmlElement("w:t")
    text.text = "1"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run = paragraph.add_run()
    for node in (begin, instr, separate, text, end):
        run._r.append(node)
    style_run(run, size=9, color=MUTED)


def configure(doc: Document, short_title: str) -> None:
    section = doc.sections[0]
    section.page_width = Inches(8.5)
    section.page_height = Inches(11)
    section.top_margin = section.right_margin = section.bottom_margin = section.left_margin = Inches(1)
    section.header_distance = section.footer_distance = Inches(0.492)

    styles = doc.styles
    normal = styles["Normal"]
    normal.font.name = FONT
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    normal.font.size = Pt(11)
    normal.font.color.rgb = RGBColor.from_string(INK)
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.25
    for name, size, color, before, after in (
        ("Title", 30, DARK_BLUE, 0, 8),
        ("Heading 1", 16, BLUE, 18, 10),
        ("Heading 2", 13, BLUE, 14, 7),
        ("Heading 3", 12, DARK_BLUE, 10, 5),
    ):
        style = styles[name]
        style.font.name = FONT
        style._element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
        style.font.size = Pt(size)
        style.font.bold = name != "Title"
        style.font.color.rgb = RGBColor.from_string(color)
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)
        style.paragraph_format.keep_with_next = True

    header = section.header
    hp = header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    style_run(hp.add_run(f"AI-SSAS｜{short_title}"), size=8.5, color=MUTED)
    footer = section.footer
    fp = footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    style_run(fp.add_run(f"版本 {DOCUMENT_VERSION}　｜　{DOCUMENT_DATE}　｜　第 "), size=9, color=MUTED)
    field(fp, "PAGE")
    style_run(fp.add_run(" 頁"), size=9, color=MUTED)


def cover(doc: Document, title: str, subtitle: str, scope: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(76)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    style_run(p.add_run("AI-SSAS"), size=12, bold=True, color=GOLD)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(8)
    style_run(p.add_run(title), size=30, bold=True, color=DARK_BLUE)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(48)
    style_run(p.add_run(subtitle), size=15, color=BLUE)
    table = doc.add_table(rows=4, cols=2)
    set_table_geometry(table, [2700, 6660])
    for idx, (label, value) in enumerate((
        ("文件版本", DOCUMENT_VERSION),
        ("基準日期", "2026 年 9 月 10 日"),
        ("適用範圍", scope),
        ("依據", f"PostgreSQL migrations {MIGRATION_RANGE}、canonical source 與部署交接紀錄"),
    )):
        table.cell(idx, 0).text = label
        table.cell(idx, 1).text = value
        set_cell_fill(table.cell(idx, 0), PALE)
        for run in table.cell(idx, 0).paragraphs[0].runs:
            style_run(run, bold=True, color=DARK_BLUE)
        for run in table.cell(idx, 1).paragraphs[0].runs:
            style_run(run)
    add_callout(doc, "文件定位", "本手冊描述目前程式庫與部署狀態。標示為「待完成」或「規劃」的項目，不應視為已正式上線。")
    doc.add_page_break()


def add_callout(doc: Document, title: str, text: str, *, caution=False) -> None:
    table = doc.add_table(rows=1, cols=1)
    set_table_geometry(table, [9360])
    set_cell_fill(table.cell(0, 0), "FFF8E1" if caution else LIGHT)
    p = table.cell(0, 0).paragraphs[0]
    style_run(p.add_run(f"{title}｜"), bold=True, color=GOLD if caution else DARK_BLUE)
    style_run(p.add_run(text))
    doc.add_paragraph().paragraph_format.space_after = Pt(0)


def add_table(doc: Document, headers: list[str], rows: Iterable[Iterable[str]], widths: list[int]) -> None:
    rows = list(rows)
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    for i, text in enumerate(headers):
        cell = table.cell(0, i)
        cell.text = text
        set_cell_fill(cell, PALE)
        for run in cell.paragraphs[0].runs:
            style_run(run, bold=True, color=DARK_BLUE)
    header_props = table.rows[0]._tr.get_or_add_trPr()
    repeat = OxmlElement("w:tblHeader")
    repeat.set(qn("w:val"), "true")
    header_props.append(repeat)
    for row in rows:
        data_row = table.add_row()
        row_props = data_row._tr.get_or_add_trPr()
        no_split = OxmlElement("w:cantSplit")
        no_split.set(qn("w:val"), "true")
        row_props.append(no_split)
        cells = data_row.cells
        for i, value in enumerate(row):
            cells[i].text = str(value)
            for p in cells[i].paragraphs:
                p.paragraph_format.space_after = Pt(2)
                for run in p.runs:
                    style_run(run, size=9.5)
    set_table_geometry(table, widths)


def add_bullets(doc: Document, items: Iterable[str]) -> None:
    for item in items:
        p = doc.add_paragraph(style="List Bullet")
        p.paragraph_format.left_indent = Inches(0.375)
        p.paragraph_format.first_line_indent = Inches(-0.188)
        p.paragraph_format.space_after = Pt(4)
        p.paragraph_format.line_spacing = 1.25
        style_run(p.add_run(item))


def add_flow(doc: Document, nodes: list[str]) -> None:
    table = doc.add_table(rows=1, cols=len(nodes) * 2 - 1)
    widths = []
    node_width = int((9360 - (len(nodes) - 1) * 360) / len(nodes))
    for i, node in enumerate(nodes):
        cell = table.cell(0, i * 2)
        cell.text = node
        set_cell_fill(cell, PALE)
        cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        for run in cell.paragraphs[0].runs:
            style_run(run, size=9.5, bold=True, color=DARK_BLUE)
        widths.append(node_width)
        if i < len(nodes) - 1:
            arrow = table.cell(0, i * 2 + 1)
            arrow.text = "→"
            arrow.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
            for run in arrow.paragraphs[0].runs:
                style_run(run, bold=True, color=GOLD)
            widths.append(360)
    set_table_geometry(table, widths)


def contents(doc: Document, items: list[tuple[str, str]]) -> None:
    doc.add_heading("文件導覽", level=1)
    add_table(doc, ["章節", "重點"], items, [2700, 6660])
    doc.add_page_break()


def page(doc: Document, title: str) -> None:
    heading = doc.add_heading(title, level=1)
    heading.paragraph_format.page_break_before = True


SCHEMA_LABELS = {
    "public": "系統設定",
    "iam": "身分、認證與工作空間",
    "core": "核心業務與處理工作",
    "tracking": "車輛軌跡",
    "analysis": "運動學、車流與衝突分析",
    "storage": "檔案與執行清單",
    "reporting": "期間彙整與報告",
    "review": "人工審查",
    "audit": "操作稽核",
}


TABLE_PURPOSES = {
    "public._systeminfo": "保存系統級設定；root_path 與 trans_directory 是案例檔案根目錄的權威來源。",
    "iam.app_user": "會員主檔，保存登入識別、顯示名稱、狀態與最近登入時間。",
    "iam.external_identity": "會員與 Google、GitHub 等外部登入身分的對照。",
    "iam.user_profile": "會員組織、職稱、語言、時區與個人偏好。",
    "iam.workspace": "租戶／團隊邊界；Site 經由 Workspace 歸屬會員。",
    "iam.workspace_member": "會員與 Workspace 的多對多關係及角色。",
    "iam.email_verification_code": "電子郵件 OTP 驗證碼的雜湊、期限與使用狀態。",
    "iam.auth_session": "HttpOnly 登入 Session 的伺服器端撤銷與到期紀錄。",
    "iam.oauth_state": "OAuth 授權流程的短效 state 與 PKCE 驗證資料。",
    "iam.login_attempt": "登入成功／失敗事件，供防暴力破解與稽核。",
    "core.site": "調查地點主檔；屬於單一 Workspace，保存地址與 WGS84 位置。",
    "core.camera": "Site 主攝影機及目前 active Calibration 指標。",
    "core.calibration_version": "攝影機校正版本；保存八個控制點、轉換結果、品質與核准狀態。",
    "core.calibration_job": "Calibration 轉換工作狀態，連結輸入影片與輸出鳥瞰圖 Artifact。",
    "core.project": "某 Site 在特定日期／期間的分析專案，固定使用一個 Calibration。",
    "core.video_asset": "Project 的來源影片技術資訊及對應 Artifact。",
    "core.processing_run": "一次可重現的分析執行，記錄模型、追蹤器、參數與狀態。",
    "core.run_stage": "Processing Run 各處理階段、重試次數及品質摘要。",
    "core.analysis_job": "完整影片分析的持久化佇列、lease、heartbeat、重試與結果摘要。",
    "core.aerialdata_dataset": "一個 Calibration 的鳥瞰映射資料集摘要；與 Calibration 一對一。",
    "core.aerialdata": "逐像素影像座標到鳥瞰座標及 WGS84 座標的映射。",
    "tracking.raw_track_sample": "偵測／追蹤器輸出的原始逐幀車輛樣本。",
    "tracking.normalized_track": "清理、合併及插值後的車輛軌跡摘要。",
    "tracking.normalized_track_sample": "正規化軌跡的逐幀位置與來源類型。",
    "tracking.track_sample_source": "正規化樣本回溯到原始軌跡片段的貢獻關係。",
    "tracking.track_identity_map": "原始追蹤 ID 保留、分割、合併或拒絕的決策紀錄。",
    "analysis.kinematics_run": "運動學計算版本、來源簽章、平滑方法與參數。",
    "analysis.vehicle_kinematics_summary": "每車運動學統計及可用性／品質摘要。",
    "analysis.kinematics_sample": "每車逐幀平滑位置、速度、加速度與方向。",
    "analysis.video_traffic_summary": "整段影片的觀測時間、車流量、分類與速度分布。",
    "analysis.sumo_run": "一次不可變的 SUMO／TraCI 道路網路回放與來源版本。",
    "analysis.road_section_safety_sample": "逐幀道路路段前後車關係及 legacy SUMO 安全欄位。",
    "analysis.traffic_geometry_version": "場站交通分析幾何的不可變版本與 active 狀態。",
    "analysis.traffic_lane_geometry": "交通分析車道中心線、方向與屬性。",
    "analysis.traffic_detection_line": "交通量、進出與旅行時間使用的偵測線。",
    "analysis.traffic_analysis_area": "空間統計或排除使用的分析區域。",
    "analysis.traffic_analysis_run": "一次不可變的交通運行分析版本與方法參數。",
    "analysis.vehicle_operation_summary": "每車完整通行、速度、旅行時間、停等與品質摘要。",
    "analysis.vehicle_stop_episode": "每車停等事件、分類、時間與納入規則。",
    "analysis.traffic_interval_summary": "時間分桶的流量、速度、車種與暴露量摘要。",
    "analysis.traffic_line_crossing": "車輛穿越偵測線的時間、方向與速度。",
    "analysis.hard_braking_event": "依版本化門檻辨識的急減速事件。",
    "analysis.hard_acceleration_event": "依版本化門檻辨識的急加速事件。",
    "analysis.traffic_spatial_cell": "空間網格的交通速度與暴露量統計。",
    "analysis.queue_episode": "排隊形成、消散與車輛數的事件摘要。",
    "analysis.metric_definition": "TTC、PET 等安全指標的穩定定義。",
    "analysis.metric_version": "指標公式、門檻與參數的版本化內容。",
    "analysis.conflict_event": "交通衝突事件的時間、位置、嚴重度與 QA 狀態。",
    "analysis.conflict_participant": "衝突事件中的 ego、foe 或其他參與車輛。",
    "analysis.conflict_metric_value": "衝突事件依特定指標版本計算的聚合值。",
    "analysis.conflict_metric_sample": "衝突指標逐幀時間序列。",
    "analysis.conflict_analysis_run": "候選衝突或幾何驗證的不可變分析版本。",
    "analysis.ttc_analysis_run": "TTC 的不可變分析版本、公式、來源簽章與 supersedes 關係。",
    "analysis.road_section_ttc_sample": "legacy 縱向道路路段 TTC 逐幀樣本。",
    "analysis.fhwa_ttc_sample": "FHWA trajectory-path OBB TTC 的逐幀對稱車對樣本。",
    "analysis.pet_analysis_run": "PET 的不可變分析版本與來源簽章。",
    "analysis.conflict_pet_result": "每個衝突事件的 PET 結果、適用性與計算說明。",
    "analysis.ppet_analysis_run": "PPET 的不可變分析版本與來源簽章。",
    "analysis.conflict_ppet_result": "每個衝突事件的 PPET 結果、適用性與計算說明。",
    "analysis.conflict_ppet_sample": "PPET 在接觸位置的逐樣本 OBB 預測占用資料。",
    "analysis.sgap_analysis_run": "SGAP 的不可變分析版本與來源簽章。",
    "analysis.tgap_analysis_run": "TGAP 的不可變分析版本與來源簽章。",
    "analysis.drac_analysis_run": "DRAC 的不可變分析版本與來源簽章。",
    "analysis.mdrac_analysis_run": "MDRAC 的不可變分析版本與反應時間參數。",
    "analysis.br_analysis_run": "BR 的不可變分析版本與影片軌跡來源。",
    "storage.artifact": "影片、鳥瞰圖、報告等實體檔案的登錄、校驗與授權資料。",
    "storage.run_manifest": "Processing Run 的可重現清單與內容雜湊。",
    "reporting.site_analysis_period": "Site 分析期間及其總曝光量與車流統計。",
    "reporting.site_analysis_period_run": "分析期間納入或排除哪些 Processing Run。",
    "reporting.site_metric_summary": "期間、指標及車種維度的彙整、趨勢與熱點。",
    "reporting.long_term_report": "Site 長期報告版本及 JSON、HTML、PDF 產物。",
    "reporting.recommendation": "報告中的改善建議、證據、優先序與核准狀態。",
    "review.review_task": "需人工審查之業務物件、指派人、期限及完成狀態。",
    "review.review_decision": "審查人的核准、退修或拒絕決策。",
    "audit.audit_event": "重要操作的追加式稽核事件與前後摘要。",
}


ENTITY_LABELS = {
    "user": "會員", "owner_user": "擁有者會員", "actor_user": "操作者會員",
    "workspace": "工作空間", "site": "調查地點", "camera": "攝影機",
    "calibration": "Calibration 版本", "supersedes": "前一 Calibration 版本",
    "project": "分析專案", "run": "Processing Run", "supersedes_run": "前一 Processing Run",
    "manifest": "執行清單", "artifact": "Artifact", "source_artifact": "來源 Artifact",
    "reference_video_artifact": "參考影片 Artifact", "output_artifact": "輸出 Artifact",
    "evidence_artifact": "證據 Artifact", "json_artifact": "JSON 報告 Artifact",
    "html_artifact": "HTML 報告 Artifact", "pdf_artifact": "PDF 報告 Artifact",
    "dataset": "鳥瞰資料集", "kinematics_run": "運動學執行", "metric_definition": "指標定義",
    "metric_version": "指標版本", "event": "衝突事件", "period": "分析期間",
    "report": "長期報告", "task": "審查任務", "reviewer": "審查人",
    "assigned_to": "受指派會員", "approved_by": "核准會員", "created_by": "建立者會員",
    "updated_by": "最後更新者會員",
}


EXACT_COLUMN_PURPOSES = {
    "id": "此資料列的唯一識別碼。",
    "jti": "JWT Session 的唯一 Token 識別碼，用於撤銷控制。",
    "email": "會員登入電子郵件；以小寫唯一索引避免重複。",
    "password_hash": "密碼的安全雜湊；不保存明文密碼。",
    "display_name": "介面顯示的會員名稱。",
    "provider": "外部身分或 OAuth 供應商名稱。",
    "provider_user_id": "外部供應商回傳的使用者唯一 ID。",
    "provider_email": "外部供應商回傳的電子郵件。",
    "organization": "會員所屬組織。",
    "title": "會員職稱。",
    "contact": "電話、地址等彈性聯絡資料。",
    "language": "介面偏好語言。",
    "timezone": "顯示、報表或排程所使用的時區。",
    "preferences": "會員個人化偏好 JSON。",
    "storage_quota_bytes": "Workspace 可用檔案容量配額（bytes）。",
    "processing_quota": "Workspace 可用處理工作配額。",
    "role": "成員、參與者或事件中的角色；允許值由資料表約束。",
    "joined_at": "會員加入 Workspace 的時間。",
    "config_key": "系統設定鍵；為本表主鍵。",
    "config_value": "系統設定值，以 JSONB 保存型別。",
    "category": "系統設定的分類。",
    "description": "人類可讀的說明。",
    "casename": "檔案系統案例目錄名稱；在 Workspace 內唯一。",
    "address": "調查地點完整地址。",
    "city": "地址中的縣市。",
    "district": "地址中的行政區。",
    "road": "主要道路名稱。",
    "road_description": "道路型態、路口或路段的文字描述。",
    "road_type": "道路情境分類，例如 intersection 或 road_segment。",
    "data_purpose": "此 Site 被授權的調查與分析用途。",
    "location": "Site 的 WGS84 Point 幾何位置（SRID 4326）。",
    "notes": "維運或業務補充備註。",
    "resolution_width": "攝影機／影片水平解析度（pixels）。",
    "resolution_height": "攝影機／影片垂直解析度（pixels）。",
    "installation_position": "攝影機安裝位置。",
    "view_direction": "攝影機拍攝方向。",
    "lens": "鏡頭或焦距描述。",
    "mount_notes": "安裝高度、朝向、遮蔽等說明。",
    "active_calibration_id": "攝影機目前採用的 active Calibration。",
    "image_control_points": "影像控制點的相容 JSON 表示。",
    "geographic_control_points": "地理控制點的相容 JSON 表示。",
    "homography_matrix": "影像到鳥瞰平面的單應矩陣。",
    "aerial_grid_width": "產生鳥瞰網格的寬度。",
    "aerial_grid_height": "產生鳥瞰網格的高度。",
    "grid_meters": "每個鳥瞰網格單位代表的公尺數。",
    "registration_matches": "影像配準找到的特徵匹配數。",
    "registration_inliers": "配準估計中的內點數。",
    "registration_inlier_ratio": "內點占匹配點比例，範圍 0 至 1。",
    "registration_rmse_px": "影像配準均方根誤差（pixels）。",
    "warnings": "Calibration 驗證警告清單。",
    "validated_at": "Calibration 完成驗證的時間。",
    "approval_reason": "核准或拒絕 Calibration 的原因。",
    "survey_date": "現地調查日期。",
    "period": "調查或報表涵蓋的日期／時間範圍。",
    "weather": "調查期間天候。",
    "road_condition": "調查期間路面狀況。",
    "artifact_id": "來源影片對應的 Artifact。",
    "checksum_sha256": "內容 SHA-256 雜湊，用於完整性及去重查核。",
    "size_bytes": "檔案大小（bytes）。",
    "mime_type": "檔案 MIME 類型。",
    "width": "影片畫面寬度（pixels）。",
    "height": "影片畫面高度（pixels）。",
    "fps": "影片每秒影格數。",
    "frame_count": "影片總影格數。",
    "duration_seconds": "影片或軌跡持續秒數。",
    "captured_at": "影片實際拍攝時間。",
    "time_source": "影片時間戳來源。",
    "git_commit": "執行時程式碼 Git commit，用於重現。",
    "model_name": "偵測模型名稱。",
    "model_version": "偵測模型版本。",
    "tracker_name": "追蹤器名稱。",
    "tracker_version": "追蹤器版本。",
    "metric_registry_version": "執行使用的安全指標登錄版本。",
    "parameters": "演算法或版本的參數 JSON。",
    "error_summary": "工作失敗時的人類可讀錯誤摘要。",
    "sequence": "Run 階段的執行順序。",
    "attempt": "同一 Run 階段的嘗試次數。",
    "warning": "Run 階段的警告清單。",
    "error": "Run 階段的結構化錯誤內容。",
    "quality_summary": "Run 階段的結構化品質摘要。",
    "raw_track_id": "追蹤器輸出的原始軌跡 ID。",
    "raw_segment_id": "原始軌跡分段 ID。",
    "frame_number": "從 0 起算的影片影格編號。",
    "time_seconds": "相對影片開始時間（秒）。",
    "class_id": "偵測或車種分類 ID。",
    "confidence": "模型偵測信心分數。",
    "bbox_x1": "物件框左側影像 X 座標。", "bbox_y1": "物件框上側影像 Y 座標。",
    "bbox_x2": "物件框右側影像 X 座標。", "bbox_y2": "物件框下側影像 Y 座標。",
    "image_x": "影像像素 X 座標。", "image_y": "影像像素 Y 座標。",
    "aerial_x_m": "鳥瞰平面 X 座標（公尺）。", "aerial_y_m": "鳥瞰平面 Y 座標（公尺）。",
    "geographic_position": "WGS84 地理位置 Point（SRID 4326）。",
    "source_data": "保留來源工具的原始欄位 JSON。",
    "vehicle_id": "正規化後的車輛 ID。",
    "first_frame": "此軌跡首次出現的影格。", "last_frame": "此軌跡最後出現的影格。",
    "observation_count": "此軌跡的總觀測點數。",
    "detected_observations": "直接偵測取得的觀測點數。",
    "interpolated_observations": "插值補點的觀測點數。",
    "displacement_meters": "起點到終點的直線位移（公尺）。",
    "path_length_meters": "沿軌跡累積的路徑長度（公尺）。",
    "source_track_count": "合併為此車輛軌跡的原始軌跡數。",
    "quality_score": "品質評分。", "quality_flags": "品質問題或判定旗標清單。",
    "unusable_reason": "資料不可用時的原因。",
    "source_kind": "樣本來源：偵測、插值、合併或人工修正。",
    "synthetic": "是否為演算法產生而非原始偵測的資料。",
    "contribution_weight": "原始樣本對正規化樣本的貢獻權重。",
    "predecessor_raw_track_id": "軌跡接續前一段的原始 ID。",
    "decision": "身分合併或人工審查的決策結果。",
    "match_cost": "軌跡配對演算法的成本值。",
    "reason": "決策或排除原因。",
    "source_signature": "輸入資料簽章，用於確認運動學結果可重現。",
    "smoothing_method": "位置／速度平滑方法。", "code_version": "分析程式版本。",
    "total_points": "車輛運動學總樣本數。", "detected_points": "直接偵測樣本數。",
    "interpolated_points": "插值樣本數。", "interpolation_ratio": "插值樣本比例。",
    "mean_speed_mps": "平均速度（m/s）。", "median_speed_mps": "速度中位數（m/s）。",
    "p85_speed_mps": "第 85 百分位速度（m/s）。", "max_speed_mps": "最大速度（m/s）。",
    "mean_acceleration_mps2": "平均加速度（m/s²）。", "max_acceleration_mps2": "最大加速度（m/s²）。",
    "min_longitudinal_acceleration_mps2": "最小縱向加速度（m/s²）。",
    "smoothed_distance_m": "由平滑軌跡計算的行駛距離（公尺）。", "usable": "此車輛資料是否可進入後續分析。",
    "x_smooth_m": "平滑後 X 座標（公尺）。", "y_smooth_m": "平滑後 Y 座標（公尺）。",
    "vx_mps": "X 軸速度（m/s）。", "vy_mps": "Y 軸速度（m/s）。", "speed_mps": "合成速度（m/s）。",
    "ax_mps2": "X 軸加速度（m/s²）。", "ay_mps2": "Y 軸加速度（m/s²）。",
    "longitudinal_acceleration_mps2": "沿行駛方向的縱向加速度（m/s²）。",
    "heading_rad": "行駛方向角（弧度）。", "position_weight": "此位置樣本的估計權重。",
    "speed_valid": "速度值是否通過有效性檢查。", "acceleration_valid": "加速度值是否通過有效性檢查。",
    "observation_seconds": "影片有效觀測時間（秒）。", "vehicle_count": "辨識到的車輛數。",
    "crossing_count": "通過計數線的車輛次數。", "class_composition": "各車種類別數量／比例 JSON。",
    "speed_distribution": "速度分布統計 JSON。", "exposure": "車流或時間暴露量 JSON。",
    "counting_method": "車流計數方法。", "code": "安全指標的穩定代碼。", "unit": "指標單位。",
    "danger_direction": "數值變高或變低代表較危險的方向。",
    "applicable_encounters": "指標適用的交會情境清單。", "source_system": "資料或指標來源系統。",
    "validation_status": "指標定義的驗證成熟度。", "formula": "此版本的計算公式。",
    "threshold": "此版本的風險門檻 JSON。", "sumo_version": "公式或結果適用的 SUMO 版本。",
    "effective_from": "指標版本開始生效時間。", "event_type": "衝突事件類型。",
    "encounter_type": "車輛交會型態。", "begin_time_seconds": "事件開始的影片相對時間（秒）。",
    "critical_time_seconds": "事件風險最高的影片相對時間（秒）。",
    "end_time_seconds": "事件結束的影片相對時間（秒）。",
    "aerial_position": "事件在鳥瞰平面上的 Point 位置。", "severity": "事件嚴重度分類。",
    "qa_status": "事件品質審查狀態。", "participant_order": "同角色參與者的顯示／處理順序。",
    "aggregation": "指標值的聚合方式：min、max、mean 或 event_value。",
    "value": "計算出的指標數值。", "value_time_seconds": "聚合值發生的影片相對時間（秒）。",
    "artifact_type": "檔案產物類型。", "stage": "產生 Artifact 的處理階段。",
    "storage_backend": "檔案儲存後端：local、MinIO 或 S3。", "storage_key": "物件儲存的鍵值。",
    "relative_path": "相對於系統 root_path 的安全檔案路徑。", "access_level": "檔案存取層級。",
    "retention_class": "資料保留政策分類。", "available": "檔案目前是否可被取用。",
    "schema_version": "Manifest 內容格式版本。", "manifest": "執行輸入、版本與產物清單 JSON。",
    "row_count": "資料集實際資料列數。", "image_x_min": "影像 X 最小值。", "image_x_max": "影像 X 最大值。",
    "image_y_min": "影像 Y 最小值。", "image_y_max": "影像 Y 最大值。",
    "aerial_x_min": "鳥瞰 X 最小值。", "aerial_x_max": "鳥瞰 X 最大值。",
    "aerial_y_min": "鳥瞰 Y 最小值。", "aerial_y_max": "鳥瞰 Y 最大值。",
    "latitude_min": "緯度最小值。", "latitude_max": "緯度最大值。",
    "longitude_min": "經度最小值。", "longitude_max": "經度最大值。",
    "imported_at": "資料集完成匯入的時間。", "x": "鳥瞰影像 X 座標。", "y": "鳥瞰影像 Y 座標。",
    "latitude": "WGS84 緯度。", "longitude": "WGS84 經度。",
    "total_video_seconds": "期間內納入的有效影片總秒數。", "total_vehicle_count": "期間內車輛總數。",
    "calculated_at": "期間彙整完成計算的時間。", "included": "此 Run 是否納入期間報表。",
    "exclusion_reason": "Run 被排除於期間報表的原因。", "time_bucket": "報表時段分組。",
    "vehicle_class": "報表車種類別。", "event_count": "彙整後事件數量。",
    "conflict_rate_per_1000_vehicles": "每千車衝突事件率。", "distribution": "指標分布統計 JSON。",
    "trend": "指標時間趨勢 JSON。", "hotspot": "空間熱點幾何資料。",
    "data_cutoff_at": "報告使用資料的截止時間。", "version_boundaries": "報告鎖定的模型、指標及資料版本邊界。",
    "recommendation_type": "改善建議類型。", "problem_statement": "建議要解決的問題陳述。",
    "evidence": "支持建議的證據清單。", "related_metrics": "與建議關聯的指標清單。",
    "measure": "建議採取的工程或管理措施。", "expected_effect": "預期改善效果。",
    "priority": "建議優先序。", "source": "建議來源：AI、人工或混合。",
    "object_type": "受審查或稽核的物件類型。", "object_id": "受審查或稽核的物件識別碼。",
    "due_at": "審查任務期限。", "details": "審查決策的結構化補充內容。",
    "actor_type": "操作者類型：會員、Worker、系統或 migration。", "action": "發生的操作名稱。",
    "before_summary": "操作前資料摘要 JSON。", "after_summary": "操作後資料摘要 JSON。",
    "ip_address": "請求來源 IP 位址。", "request_id": "跨 API／日誌追蹤的請求 ID。",
    "sent_to": "OTP 寄送的電子郵件地址。", "code_digest": "OTP 驗證碼雜湊；不保存明碼。",
    "attempts": "此 OTP 已嘗試驗證次數。", "expires_at": "憑證、Session 或 state 到期時間。",
    "consumed_at": "OTP 或 OAuth state 被成功使用的時間。", "issued_at": "Session 發行時間。",
    "revoked_at": "Session 被撤銷的時間。", "user_agent": "登入請求的瀏覽器 User-Agent。",
    "state_digest": "OAuth state 的雜湊值。", "code_verifier": "OAuth PKCE code verifier。",
    "return_to": "OAuth 完成後允許返回的站內路徑。", "successful": "登入嘗試是否成功。",
    "queued_at": "工作排入佇列的時間。", "started_at": "處理開始時間。",
    "finished_at": "處理結束時間。", "approved_at": "完成核准的時間。",
    "created_at": "資料列建立時間。", "updated_at": "資料列最後更新時間。",
    "last_login_at": "最近一次登入時間。", "completed_at": "任務完成時間。",
    "reviewed_at": "審查決策時間。", "metadata": "可擴充的結構化中繼資料 JSON。",
    "status": "此物件的生命週期狀態；允許值由 CHECK 約束。", "version": "物件或格式版本號。",
    "name": "人類可讀名稱。",
}


CONTROL_POINT_PURPOSES = {
    "lt_image_x": "LT（左上）影像點 X 像素。", "lt_image_y": "LT（左上）影像點 Y 像素。",
    "rt_image_x": "RT（右上）影像點 X 像素。", "rt_image_y": "RT（右上）影像點 Y 像素。",
    "lb_image_x": "LB（左下）影像點 X 像素。", "lb_image_y": "LB（左下）影像點 Y 像素。",
    "rb_image_x": "RB（右下）影像點 X 像素。", "rb_image_y": "RB（右下）影像點 Y 像素。",
    "lte_latitude": "LTE（左上地理點）WGS84 緯度。", "lte_longitude": "LTE（左上地理點）WGS84 經度。",
    "rte_latitude": "RTE（右上地理點）WGS84 緯度。", "rte_longitude": "RTE（右上地理點）WGS84 經度。",
    "lbe_latitude": "LBE（左下地理點）WGS84 緯度。", "lbe_longitude": "LBE（左下地理點）WGS84 經度。",
    "rbe_latitude": "RBE（右下地理點）WGS84 緯度。", "rbe_longitude": "RBE（右下地理點）WGS84 經度。",
}


def split_sql_items(body: str) -> list[str]:
    items, current, depth, quote = [], [], 0, None
    for char in body:
        if quote:
            current.append(char)
            if char == quote:
                quote = None
            continue
        if char in ("'", '"'):
            quote = char
            current.append(char)
        elif char == "(":
            depth += 1
            current.append(char)
        elif char == ")":
            depth -= 1
            current.append(char)
        elif char == "," and depth == 0:
            items.append(" ".join("".join(current).split()))
            current = []
        else:
            current.append(char)
    if current:
        items.append(" ".join("".join(current).split()))
    return [item for item in items if item]


def extract_create_tables(sql: str) -> list[tuple[str, str]]:
    result = []
    pattern = re.compile(r"CREATE TABLE(?:\s+IF\s+NOT\s+EXISTS)?\s+([a-z_]+\.[a-z_]+)\s*\(", re.I)
    for match in pattern.finditer(sql):
        start, depth, quote = match.end(), 1, None
        pos = start
        while pos < len(sql) and depth:
            char = sql[pos]
            if quote:
                if char == quote:
                    quote = None
            elif char in ("'", '"'):
                quote = char
            elif char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            pos += 1
        result.append((match.group(1).lower(), sql[start:pos - 1]))
    return result


def parse_column(item: str) -> dict[str, str] | None:
    if re.match(r"^(PRIMARY|FOREIGN|UNIQUE|CHECK|CONSTRAINT)\b", item, re.I):
        return None
    match = re.match(r"([a-z_][a-z0-9_]*)\s+(.+)$", item, re.I)
    if not match:
        return None
    name, rest = match.group(1).lower(), match.group(2)
    type_match = re.match(r"(double\s+precision|geometry(?:\([^)]*\))?|[a-z]+)(?:\s+|$)(.*)", rest, re.I)
    if not type_match:
        return None
    data_type, rules = " ".join(type_match.group(1).split()), type_match.group(2)
    constraints = []
    inline_pk = bool(re.search(r"PRIMARY KEY", rules, re.I))
    if inline_pk:
        constraints.append("PK")
    constraints.append("必填" if re.search(r"NOT NULL", rules, re.I) or inline_pk else "可空值")
    if re.search(r"\bUNIQUE\b", rules, re.I):
        constraints.append("UNIQUE")
    ref = re.search(r"REFERENCES\s+([a-z_]+\.[a-z_]+)\s*\(([^)]+)\)", rules, re.I)
    if ref:
        constraints.append(f"FK→{ref.group(1)}({ref.group(2).strip()})")
    default = re.search(r"DEFAULT\s+(.+?)(?=\s+(?:CHECK|REFERENCES|UNIQUE|PRIMARY|NOT NULL|GENERATED)\b|$)", rules, re.I)
    if default:
        constraints.append(f"預設 {default.group(1).strip()}")
    if re.search(r"\bCHECK\s*\(", rules, re.I):
        constraints.append("CHECK")
    return {"name": name, "type": data_type, "constraints": "；".join(constraints)}


def database_catalog() -> OrderedDict[str, list[dict[str, str]]]:
    migration_dir = OUT.parents[1] / "migrations"
    catalog: OrderedDict[str, list[dict[str, str]]] = OrderedDict()
    table_items: dict[str, list[str]] = {}
    migration_sql = []
    for path in sorted(migration_dir.glob("[0-9][0-9][0-9]_*.sql")):
        sql = path.read_text(encoding="utf-8")
        migration_sql.append(sql)
        for table_name, body in extract_create_tables(sql):
            items = split_sql_items(body)
            columns = [column for item in items if (column := parse_column(item))]
            if table_name not in catalog:
                catalog[table_name] = columns
                table_items[table_name] = items
            else:
                existing = {column["name"] for column in catalog[table_name]}
                catalog[table_name].extend(column for column in columns if column["name"] not in existing)

    for sql in migration_sql:
        for match in re.finditer(r"ALTER TABLE\s+([a-z_]+\.[a-z_]+)\s+(.*?);", sql, re.I | re.S):
            table_name, body = match.group(1).lower(), match.group(2)
            if table_name not in catalog:
                continue
            existing = {column["name"] for column in catalog[table_name]}
            for item in split_sql_items(body):
                add = re.match(r"ADD COLUMN(?: IF NOT EXISTS)?\s+(.+)$", item, re.I)
                if not add:
                    continue
                column = parse_column(add.group(1))
                if column and column["name"] not in existing:
                    catalog[table_name].append(column)
                    existing.add(column["name"])

    additions = {
        "core.site": [("road_type", "text"), ("data_purpose", "text")],
        "core.camera": [("lens", "text"), ("mount_notes", "text")],
    }
    for table_name, fields in additions.items():
        existing = {column["name"] for column in catalog[table_name]}
        for name, data_type in fields:
            if name not in existing:
                catalog[table_name].append({"name": name, "type": data_type, "constraints": "可空值"})

    for table_name, items in table_items.items():
        by_name = {column["name"]: column for column in catalog[table_name]}
        for item in items:
            pk = re.search(r"PRIMARY KEY\s*\(([^)]+)\)", item, re.I)
            if pk:
                for name in pk.group(1).split(","):
                    column = by_name.get(name.strip())
                    if column and "PK" not in column["constraints"]:
                        parts = [part for part in column["constraints"].split("；") if part not in {"PK", "必填", "可空值"}]
                        column["constraints"] = "；".join(["PK", "必填", *parts])
            unique = re.search(r"^UNIQUE\s*\(([^)]+)\)", item, re.I)
            if unique:
                for name in unique.group(1).split(","):
                    column = by_name.get(name.strip())
                    if column and "UNIQUE" not in column["constraints"]:
                        column["constraints"] += "；複合 UNIQUE"
            fk = re.search(r"FOREIGN KEY\s*\(([^)]+)\)\s*REFERENCES\s+([a-z_]+\.[a-z_]+)\s*\(([^)]+)\)", item, re.I)
            if fk:
                sources = [part.strip() for part in fk.group(1).split(",")]
                targets = [part.strip() for part in fk.group(3).split(",")]
                for source, target in zip(sources, targets):
                    column = by_name.get(source)
                    if column and "FK→" not in column["constraints"]:
                        column["constraints"] += f"；FK→{fk.group(2)}({target})"

    deferred_fks = {
        ("core.camera", "active_calibration_id"): "core.calibration_version(id)",
        ("core.video_asset", "artifact_id"): "storage.artifact(id)",
        ("core.processing_run", "manifest_id"): "storage.run_manifest(id)",
        ("analysis.conflict_event", "evidence_artifact_id"): "storage.artifact(id)",
    }
    for (table_name, field_name), target in deferred_fks.items():
        column = next(column for column in catalog[table_name] if column["name"] == field_name)
        if "FK→" not in column["constraints"]:
            column["constraints"] += f"；FK→{target}"

    schema_order = {name: index for index, name in enumerate(SCHEMA_LABELS)}
    return OrderedDict(sorted(catalog.items(), key=lambda item: (schema_order[item[0].split('.')[0]], item[0])))


def column_purpose(table_name: str, column_name: str) -> str:
    if column_name in CONTROL_POINT_PURPOSES:
        return CONTROL_POINT_PURPOSES[column_name]
    if column_name in EXACT_COLUMN_PURPOSES:
        return EXACT_COLUMN_PURPOSES[column_name]
    if column_name in ENTITY_LABELS:
        return f"關聯至{ENTITY_LABELS[column_name]}的識別碼。"
    if column_name.endswith("_id"):
        base = column_name[:-3]
        label = ENTITY_LABELS.get(base, base.replace("_", " "))
        return f"關聯至{label}的識別碼。"
    if column_name.endswith("_at"):
        return f"{column_name[:-3].replace('_', ' ')}事件發生時間。"
    purpose = TABLE_PURPOSES.get(table_name, "此分析或處理版本的結構化資料")
    return f"保存 {purpose.split('；')[0]}所需的 {column_name} 屬性。"


def add_dictionary_table(doc: Document, rows: list[tuple[str, str, str, str]]) -> None:
    table = doc.add_table(rows=1, cols=4)
    table.style = "Table Grid"
    headers = ("欄位", "資料型別", "限制／關聯", "用途")
    for index, label in enumerate(headers):
        cell = table.cell(0, index)
        cell.text = label
        set_cell_fill(cell, PALE)
        for run in cell.paragraphs[0].runs:
            style_run(run, size=8.5, bold=True, color=DARK_BLUE)
    header_props = table.rows[0]._tr.get_or_add_trPr()
    repeat = OxmlElement("w:tblHeader")
    repeat.set(qn("w:val"), "true")
    header_props.append(repeat)
    for row in rows:
        data_row = table.add_row()
        row_props = data_row._tr.get_or_add_trPr()
        no_split = OxmlElement("w:cantSplit")
        no_split.set(qn("w:val"), "true")
        row_props.append(no_split)
        cells = data_row.cells
        for index, value in enumerate(row):
            cells[index].text = value
            for paragraph in cells[index].paragraphs:
                paragraph.paragraph_format.space_after = Pt(0)
                paragraph.paragraph_format.line_spacing = 1.05
                for run in paragraph.runs:
                    style_run(run, size=8.2)
    set_table_geometry(table, [1900, 1500, 2600, 3360])


def database_manual() -> None:
    catalog = database_catalog()
    table_count = len(catalog)
    column_count = sum(len(columns) for columns in catalog.values())
    doc = Document()
    configure(doc, "資料庫結構手冊")
    cover(
        doc,
        "資料庫結構手冊",
        "PostgreSQL / PostGIS 完整資料字典與關聯",
        f"資料庫 ssas；migration {MIGRATION_RANGE}；{table_count} 張表、{column_count} 個欄位",
    )
    contents(doc, [
        ("1. 資料庫總覽", "Schema 分工、資料歸屬與命名規則"),
        ("2. 核心關聯與完整性", "Workspace、Site、Calibration、Run 與 Artifact"),
        ("3. 完整資料字典", "逐表列出每個欄位、型別、限制／關聯及用途"),
        ("4. 索引、Trigger 與版本", "效能索引、Active Calibration 規則及 migration"),
        ("5. 維運查核", "一致性、備份、還原及資料安全"),
    ])

    doc.add_heading("1. 資料庫總覽", level=1)
    doc.add_paragraph(
        f"AI-SSAS 的正式主資料庫為 PostgreSQL ssas，啟用 pgcrypto 與 PostGIS。本版依 migrations {MIGRATION_RANGE} 彙整，"
        f"共涵蓋 {table_count} 張資料表與 {column_count} 個欄位。UUID 是主要業務識別碼，時間以 timestamptz 保存，"
        "WGS84 空間欄位使用 SRID 4326；大型檔案只在 storage.artifact 登錄，不直接寫入資料庫。"
    )
    schema_rows = []
    for schema, label in SCHEMA_LABELS.items():
        tables = [name for name in catalog if name.startswith(schema + ".")]
        schema_rows.append((schema, label, str(len(tables)), "、".join(name.split(".")[1] for name in tables)))
    add_table(doc, ["Schema", "責任", "表數", "資料表"], schema_rows, [1300, 2300, 720, 5040])

    page(doc, "2. 核心關聯與完整性")
    add_flow(doc, ["app_user", "workspace", "site", "camera"])
    add_flow(doc, ["calibration_version", "aerialdata_dataset", "aerialdata"])
    add_flow(doc, ["project", "processing_run", "tracking / analysis", "reporting"])
    add_bullets(doc, [
        "Site 屬於 Workspace；Workspace 由 owner_user_id 指定擁有者，其他會員透過 workspace_member 取得角色。",
        "camera.site_id 目前為 UNIQUE，所以一個 Site 對應一台主攝影機；攝影機可保留多個 Calibration 版本。",
        "每台攝影機最多一個 active Calibration；啟用時還必須存在 ready、非空的一對一 aerialdata_dataset。",
        "Processing Run 固定引用 Project 與 Calibration；分析、軌跡、報表與 Artifact 均可追溯到該 Run。",
        "Artifact 保存相對路徑、checksum、大小與存取層級；案例檔案根目錄由 public._systeminfo 決定。",
    ])

    schema_number = 3
    for schema, schema_label in SCHEMA_LABELS.items():
        schema_tables = [(name, columns) for name, columns in catalog.items() if name.startswith(schema + ".")]
        page(doc, f"{schema_number}. {schema} Schema｜{schema_label}")
        doc.add_paragraph(f"本章包含 {len(schema_tables)} 張表；以下逐一列出所有欄位及其用途。")
        first_block = True
        for table_name, columns in schema_tables:
            purpose = TABLE_PURPOSES.get(table_name, "保存此領域的結構化資料。")
            rows = [
                (column["name"], column["type"], column["constraints"], column_purpose(table_name, column["name"]))
                for column in columns
            ]
            chunks = [rows[index:index + 10] for index in range(0, len(rows), 10)]
            for chunk_index, chunk in enumerate(chunks):
                if not first_block:
                    doc.add_page_break()
                heading_text = table_name if chunk_index == 0 else f"{table_name}（續）"
                doc.add_heading(heading_text, level=2)
                paragraph = doc.add_paragraph()
                paragraph.paragraph_format.space_after = Pt(5)
                style_run(paragraph.add_run("資料表用途｜"), bold=True, color=DARK_BLUE)
                style_run(paragraph.add_run(purpose if chunk_index == 0 else "續列本表欄位。"))
                add_dictionary_table(doc, chunk)
                first_block = False
        schema_number += 1

    page(doc, f"{schema_number}. 索引、Trigger 與 Migration")
    add_table(doc, ["機制", "用途"], [
        ("部分唯一索引 calibration_one_active_per_camera_uq", "保證每台攝影機最多一筆 status='active' Calibration。"),
        ("calibration_ready_dataset_ck", "在交易提交前檢查 active/approved Calibration 八點齊全，且有 ready、非空 aerialdata。"),
        ("PostGIS GiST 索引", "加速 Site、軌跡樣本、衝突事件與報表熱點的空間查詢。"),
        ("時間／狀態複合索引", "加速 Job、Run、稽核、登入及審查佇列查詢。"),
        ("aerialdata 複合索引", "支援 dataset 內 image、aerial 與 latitude/longitude 雙向查找。"),
    ], [3600, 5760])
    add_table(doc, ["Migration", "結構變更"], [
        ("001", "初始 Schema、核心／追蹤／分析／儲存／報表／審查／稽核表、索引與系統設定。"),
        ("002", "相容部署的 Calibration 八點欄位、aerialdata_dataset、aerialdata 與啟用 Trigger。"),
        ("003", "email_verification_code、auth_session、oauth_state、login_attempt。"),
        ("004", "core.site 加 road_type/data_purpose；core.camera 加 lens/mount_notes；API 最小權限。"),
        ("005", "Calibration 參考影片 Artifact 與 _systeminfo 讀取權限。"),
        ("006", "新增 core.calibration_job 及 Calibration 轉換所需資料表權限。"),
        ("007–010", "Calibration replace、Project/軌跡 API、追蹤影片 highlight 與 SUMO 道路路段分析。"),
        ("011–013", "交通幾何、整段運行分析、速度方法 v2 與 overview running speed。"),
        ("014–016", "版本化衝突分析、實體車身淨距 TTC 與人工 QA 歷史。"),
        ("017–024", "PET、PPET、SGAP、TGAP、DRAC、MDRAC、BR 與事件計算說明。"),
        ("025", "持久化完整分析 Job、lease、heartbeat 與重試。"),
        ("026–033", "FHWA/video-OBB TTC、PET、PPET、DRAC、MDRAC、SGAP、TGAP、BR 與版本來源修正。"),
    ], [1500, 7860])

    page(doc, f"{schema_number + 1}. 維運與一致性查核")
    add_callout(doc, "正式資料來源", "PostgreSQL 是權威資料庫。template.db 與 geocord 暫存 SQLite 不得作為正式主資料來源；大型檔案則需與 Artifact 登錄一起備份。", caution=True)
    add_bullets(doc, [
        "Schema 變更一律新增 migration；部署前備份並在交易中執行，完成後核對資料表、欄位、約束與權限。",
        "確認 camera.active_calibration_id 與唯一 active Calibration 一致，且對應 dataset 為 ready、row_count > 0。",
        "抽查 storage.artifact.relative_path、checksum_sha256、size_bytes 與實體檔案一致，且路徑未逸出系統根目錄。",
        "監控 queued／processing calibration_job 與 processing_run 的停留時間、started_at 及 error_summary。",
        "備份與還原演練必須同時涵蓋 PostgreSQL、/home/eric/data/trans 與部署 rollback backups。",
        "密碼、OTP、OAuth state 等敏感資料只保存安全雜湊或受保護值，不得輸出到手冊、日誌或前端。",
    ])
    doc.save(OUT / "AI-SSAS_資料庫結構手冊.docx")
    print(f"database catalog: {table_count} tables, {column_count} columns")


def website_manual() -> None:
    doc = Document()
    configure(doc, "網站架構手冊")
    cover(doc, "網站架構手冊", "React / Vite 前端、路由與 API 整合", "frontend/ 原始碼與 Nginx 正式站台")
    contents(doc, [
        ("1. 網站總覽", "建置、服務與來源界線"),
        ("2. 路由與頁面", "公開頁、受保護頁與 Site 工作區"),
        ("3. 前端分層", "Context、Query、元件與 Web Worker"),
        ("4. Calibration 與 Project", "校正、影片上傳、Run 輪詢、分析工作區與產物"),
        ("5. 維護與驗證", "修改、建置、HLS、部署與已知限制"),
    ])
    doc.add_heading("1. 網站總覽", level=1)
    add_flow(doc, ["瀏覽器", "Nginx :80", "React SPA", "FastAPI /api"])
    doc.add_paragraph("網站原始碼位於 frontend/src，使用 React 18、Vite 6、React Router、TanStack Query、Tailwind CSS 與 Radix UI 衍生元件。Nginx 僅提供 frontend/dist 的正式建置結果；任何畫面修改都必須改原始碼並重新執行 npm run build。")
    add_table(doc, ["層次", "位置", "責任"], [
        ("入口", "src/main.jsx / App.jsx", "啟動 React、路由、AuthProvider、QueryClient 與通知元件"),
        ("頁面", "src/pages", "公開登入流程、Dashboard、Sites、SiteDetail、Account、Settings"),
        ("功能元件", "src/components/sites", "Site 卡片、地圖、總覽、Calibration 與 Project 分頁"),
        ("通用 UI", "src/components/ui", "表單、Dialog、Table、Tabs、Toast 等可重用元件"),
        ("狀態與工具", "src/lib / src/hooks", "認證狀態、Query Client、Google Maps 載入、i18n 與 hooks"),
        ("背景上傳", "src/workers", "Calibration 大型影片串流與進度回報"),
    ], [1500, 2880, 4980])

    page(doc, "2. 路由與頁面結構")
    add_table(doc, ["路徑", "存取", "用途"], [
        ("/", "公開", "首頁與產品入口"),
        ("/login、/register", "公開", "登入、註冊與 OTP 驗證"),
        ("/forgot-password、/reset-password", "公開", "密碼復原；reset API 目前尚未實作完成"),
        ("/dashboard", "需登入", "帳戶入口與 Site 統計摘要"),
        ("/sites", "需登入", "地點清單、搜尋、地圖與新增"),
        ("/sites/:id", "需登入", "Site 總覽、Calibration、Project 與長期分析工作區"),
        ("/account、/settings", "需登入", "個人帳號與系統/團隊設定入口"),
    ], [2520, 1440, 5400])
    doc.add_heading("導覽策略", level=2)
    doc.add_paragraph("舊版平面模組路由（projects、videos、jobs、trajectories、conflicts、reports 等）目前統一導回 Sites，表明 V1.5 的資訊架構以「地點」為主軸。Project 與分析功能應在 SiteDetail 中展開，而非重新建立平行資料入口。")
    add_callout(doc, "認證邊界", "ProtectedRoute 包覆所有業務頁。AuthProvider 先載入公開設定與目前使用者；未登入導向 /login，資料 API 仍會在後端再次驗證工作空間權限。")

    page(doc, "3. 前端資料與元件分層")
    add_flow(doc, ["Page", "Feature Component", "Query / fetch", "FastAPI"])
    add_bullets(doc, [
        "頁面元件負責路由參數、分頁切換與高階組合；功能元件封裝地圖、表單與分析卡片。",
        "TanStack Query 管理伺服器狀態、快取、重新抓取與 mutation 後刷新；認證資訊由 AuthContext 集中管理。",
        "Google Maps 金鑰由已認證的 /api/config/maps 取得，前端不把私密設定寫入原始碼。",
        "大型影片上傳以 Web Worker 執行，主畫面只接收進度、成功或錯誤訊息，避免 UI 執行緒卡住。",
        "所有 /api 請求與網頁同源，由 Nginx 代理到 127.0.0.1:8000。",
    ])
    doc.add_heading("Site 工作區元件", level=2)
    add_table(doc, ["元件", "用途"], [
        ("SiteOverviewTab", "地點屬性、校正/分析入口、地圖與即時摘要"),
        ("SiteCalibrationTab", "參考影片、Frame 0、衛星地圖八點座標、Job 輪詢與鳥瞰圖"),
        ("SiteProjectsTab", "Project 影片上傳、縮圖、持久 Job 狀態與結果入口"),
        ("ProjectWorkspace", "分析總覽、軌跡、交通、衝突、八項 SSM 與報告"),
        ("SiteLongtermTab", "長期趨勢與報告的展示骨架"),
        ("GoogleMapPicker", "Site 中心、四個地理控制點、方向與全螢幕控制"),
        ("SitePropertiesFields", "Site 新增/編輯共用欄位與驗證"),
    ], [3000, 6360])

    page(doc, "4. Calibration 與 Project 分析流程")
    add_flow(doc, ["上傳影片", "選取 8 點", "建立 Job", "顯示鳥瞰圖"])
    add_table(doc, ["區塊", "互動與資料"], [
        ("影片", "顯示第 0 幀；影像點 LT/RT/LB/RB 使用像素座標"),
        ("衛星地圖", "地理點 LTE/RTE/LBE/RBE 使用緯度/經度；Q/E/Z/C 快捷鍵選點"),
        ("座標表", "八點可直接輸入；初始值取自 Site API 的 active Calibration"),
        ("轉換按鈕", "「儲存 Calibration 並轉換」提交八點與參考影片 Artifact ID"),
        ("Job 狀態", "前端輪詢 /api/calibration-jobs/{job_id}，呈現 queued、processing、completed 或 failed"),
        ("鳥瞰圖", "completed 後使用輸出 Artifact ID 向內容 API 取回 aerialmap.jpg"),
    ], [2200, 7160])
    doc.add_heading("成功與失敗行為", level=2)
    add_bullets(doc, [
        "成功：新 Calibration 變 active、舊 active 變 superseded，Site Query 重新整理並顯示新鳥瞰圖。",
        "失敗：顯示 error_summary，舊 active Calibration 保持不變；新版本標為 rejected。",
        "送出期間應鎖定重複提交，避免同一組資料建立多個版本。",
        "介面不得直接讀取伺服器絕對路徑；影像一律經授權 Artifact API 提供。",
    ])
    doc.add_heading("Project 完整分析", level=2)
    add_flow(doc, ["上傳影片", "durable Job", "full-analysis-v2", "qa_required"])
    add_bullets(doc, [
        "上傳完成只表示 queued；前端輪詢 analysis job 與每個 stage attempt，不能提前顯示分析完成。",
        "完成後依 Run ID 讀取軌跡、交通分析、衝突、八項 SSM 與報告，不使用固定案例或示範數字。",
        "Run 產物由 /api/runs/{run_id}/artifacts 列出；下載使用回傳的 content_url。",
        "HLS 使用 /hls/{casename}/{run_id}/{tracking|aerial|network}/index.m3u8，HTTPS 由 VITE_STREAM_ORIGIN 指定串流來源。",
    ])

    page(doc, "5. 修改、建置與驗證")
    add_table(doc, ["步驟", "命令 / 判定"], [
        ("修改", "只編輯 frontend/src；保留 frontend/dist 為建置產物"),
        ("靜態檢查", "在 frontend/ 執行 npm run lint"),
        ("型別檢查", "npm run typecheck 有既知 JSX baseline 失敗，不可用關閉規則掩蓋"),
        ("正式建置", "在 frontend/ 執行 npm run build"),
        ("部署確認", "確認 Nginx 服務的 index.html checksum 與 frontend/dist/index.html 一致"),
        ("功能驗證", "驗證 Site/Calibration、Project 上傳、Job 輪詢、Run API、HLS 及 Artifact 顯示"),
    ], [1800, 7560])
    add_callout(doc, "目前狀態", "前端已接上持久化完整分析、Run HLS 與真實 Run 資料，並移除受保護分析頁的固定 Songshan 補值。Run Artifact routes 已存在 canonical source；正式 API 程序須在 source 修改後由管理者重啟並核對 live OpenAPI。", caution=True)
    doc.add_heading("前端維護準則", level=2)
    add_bullets(doc, [
        "不得在前端硬編碼資料庫密碼、OAuth secret、Google Maps 私密設定或主機檔案路徑。",
        "畫面權限不是安全邊界；任何 mutation 都必須由 FastAPI 驗證會員與角色。",
        "地圖與上傳為瀏覽器相依功能，發布前需用真實 Chrome 與登入 Session 做端到端測試。",
        "HttpOnly Session cookie 是認證方式；不得新增 localStorage Bearer token。",
        "沒有正式資料時顯示 empty/loading/error，不得用固定 Site、Run、事件、報告或 AI 建議補值。",
        "保留中文 UI 用語一致性：Site 為調查地點、Calibration 為校正版本、Artifact 為檔案產物。",
    ])
    doc.save(OUT / "AI-SSAS_網站架構手冊.docx")


def system_arch_manual() -> None:
    doc = Document()
    configure(doc, "系統架構手冊")
    cover(doc, "系統架構手冊", "正式部署拓樸、執行環境與資料流", "/var/www/ssas 與 /home/eric/data/trans")
    contents(doc, [
        ("1. 架構總覽", "瀏覽器、Nginx、FastAPI、PostgreSQL、檔案系統"),
        ("2. 部署配置", "目錄、服務、執行環境與網路界線"),
        ("3. 分析管線", "geocord、追蹤、運動學、安全與 SUMO"),
        ("4. 安全與可靠性", "認證、授權、交易、Artifact 與回復"),
        ("5. 維運現況", "已部署、待完成、監控與容量風險"),
    ])
    doc.add_heading("1. 正式架構總覽", level=1)
    add_flow(doc, ["使用者瀏覽器", "Nginx :80", "FastAPI :8000", "PostgreSQL ssas"])
    doc.add_paragraph("Nginx 提供 React 靜態資產並將 /api/ 反向代理到本機 FastAPI；獨立 streaming server 在 port 8088 提供 Run HLS。FastAPI 處理認證、Site/Calibration/Project API、檔案授權與 Job 建立。PostgreSQL 保存權威業務資料與不可變版本；大型影片、模型產物與案例資料置於 SPA 網頁根目錄之外。")
    add_table(doc, ["元件", "正式位置 / 端點", "責任"], [
        ("React/Vite", "/var/www/ssas/frontend/dist", "SPA、地圖、表單、上傳、Job 輪詢與視覺化"),
        ("Nginx", "0.0.0.0:80", "靜態檔案、SPA fallback、/api 代理、上傳大小與逾時"),
        ("FastAPI", "127.0.0.1:8000", "同源檢查、Session、RBAC、資料 API 與 Artifact 內容"),
        ("PostgreSQL", "database ssas", "會員、Site、Calibration、Job、軌跡、分析、報表與稽核"),
        ("案例儲存", "/home/eric/data/trans/<casename>", "參考影片、專案影片、版本化 aerialmap 與分析工作目錄"),
        ("分析程式", "/var/www/ssas/aerialdata", "geocord、YOLO、tracker、kinematics、conflict 與 SUMO 工具"),
        ("分析 Worker", "ssas-analysis-worker.service", "claim durable analysis_job，呼叫唯一完整分析入口"),
        ("HLS", "/var/lib/nginx/hls；port 8088", "依 casename/run_id/kind 提供 immutable Run 串流投影"),
    ], [1560, 3300, 4500])

    page(doc, "2. 部署與執行環境")
    add_table(doc, ["面向", "現況"], [
        ("應用根目錄", "/var/www/ssas：frontend、backend、aerialdata、workers、migrations、deploy、docs"),
        ("API systemd", "ssas-api.service；WorkingDirectory=/var/www/ssas/backend；User/Group=www-data"),
        ("Worker systemd", "ssas-analysis-worker.service；入口 /var/www/ssas/workers/full_analysis_worker.py"),
        ("分析 Python", "/home/eric/anaconda3/envs/earth/bin/python"),
        ("API Python", "已安裝服務目前仍使用 /opt/ssas-api/.venv/bin/uvicorn；切換到 earth 的 unit 原始碼已 staged"),
        ("SUMO", "/usr/share/sumo 與 OS SUMO tools；不另裝 PyPI traci"),
        ("私密設定", "/var/www/ssas/.env 與 /etc/ssas/ssas-api.env；不得進入文件、前端或 Git"),
    ], [2400, 6960])
    doc.add_heading("Nginx 邊界", level=2)
    add_bullets(doc, [
        "frontend/dist 是唯一 SPA 根目錄；/api/ 代理至 loopback FastAPI。",
        "client_max_body_size 為 20 GB，代理 request buffering 關閉，讀寫逾時為 3600 秒。",
        "/assets 與 /media 有快取規則；dotfile 全面拒絕。",
        "案例資料不位於 Nginx root，授權內容由 /api/artifacts/{id}/content 回傳。",
        "HLS 由 port 8088 的 /hls/ 提供；路徑固定為 casename/run_id/tracking、aerial 或 network。",
    ])
    add_callout(doc, "服務變更規則", "程式 source 與執行中程序是兩個狀態。服務重啟後必須核對 health、live OpenAPI、Worker healthcheck 與必要 route；不得只因 source 存在就宣稱已生效。", caution=True)

    page(doc, "3. 分析與 Calibration 資料流")
    add_flow(doc, ["影片 / Frame 0", "geocord", "PostgreSQL aerialdata", "aerialmap.jpg"])
    doc.add_heading("Calibration 一次性工作", level=2)
    add_bullets(doc, [
        "API 在交易中建立 validating Calibration 與 queued calibration_job，再以一次性子程序執行 workers/calibration_job.py。",
        "Worker 以 FOR UPDATE SKIP LOCKED claim Job，從 PostgreSQL 取得八點座標、參考影片 Artifact 與 _systeminfo 路徑。",
        "geocord 產生暫存 SQLite mapping 與 aerialmap.jpg；SQLite 不再是正式資料來源。",
        "Worker 以 COPY 將 mapping 寫入 core.aerialdata，建立 dataset 與 Artifact，最後在同一交易內切換 active 版本。",
        "輸出實體路徑為 <root_path>/<trans_directory>/<casename>/calibration/<calibration_id>/aerialmap.jpg。",
    ])
    doc.add_heading("完整分析工具鏈", level=2)
    add_table(doc, ["階段", "程式 / 技術", "產物"], [
        ("座標", "geocord.py、drawroad.py", "像素↔地理/鳥瞰映射、道路底圖"),
        ("偵測", "YOLO、detect.py", "逐幀物件框與類別"),
        ("追蹤", "ByteTrack / OC-SORT、track*.py", "原始軌跡與 ID"),
        ("修補/QA", "fill_carlist_gaps.py、verify.py", "正規化軌跡、品質旗標"),
        ("運動學", "kinematics.py", "速度、加速度、方向與摘要"),
        ("模擬", "SUMO、sumotrajectory.py、replaytrajectory.py", "模擬軌跡與比較資料"),
        ("安全", "FHWA/video-OBB publishers", "TTC、PET、PPET、SGAP、TGAP、DRAC、MDRAC、BR immutable versions"),
        ("發布", "full_analysis.py", "HLS、報告、Artifact、manifest 與 pipeline audit"),
    ], [1500, 3540, 4320])
    doc.add_heading("完整分析入口", level=2)
    doc.add_paragraph("Project 影片上傳在同一交易建立 processing_run 與 core.analysis_job。常駐 Worker 使用 lease、heartbeat 與最多三次 attempt，只呼叫 run_full_analysis(run_id)；已成功 stage 不重算，中斷中的 stage 留下失敗紀錄後以新 attempt 接續。全部稽核成功後 Run 進入 qa_required，仍需人工 QA 才能 approved。")

    page(doc, "4. 安全、可靠性與復原")
    add_table(doc, ["控制", "設計"], [
        ("認證", "Email/OTP、密碼與 Google/GitHub OAuth；HttpOnly Session cookie"),
        ("請求保護", "POST/PUT/PATCH/DELETE 執行同源 Origin 驗證"),
        ("授權", "API 以 workspace_member 與角色驗證；Artifact 下載也聯結 Site/Workspace"),
        ("資料庫權限", "ssas_api 僅取得各 migration 所需的 SELECT/INSERT/UPDATE/DELETE 最小權限"),
        ("路徑安全", "相對路徑與 resolve 後必須仍位於 root_path 之下，避免 path traversal"),
        ("一致性", "Calibration 切換與 dataset/artifact 發布使用資料庫交易；失敗不影響舊 active"),
        ("可追溯", "checksum、版本、run manifest、audit_event 與 supersedes 關係"),
    ], [2100, 7260])
    doc.add_heading("備份單位", level=2)
    doc.add_paragraph("可還原的完整備份必須同時包含 PostgreSQL、/home/eric/data/trans、部署設定來源與 rollback backups。僅備份資料庫會遺失影片與影像；僅備份檔案則會遺失版本、關聯與授權。")

    page(doc, "5. 維運現況與風險")
    add_table(doc, ["項目", "狀態", "影響 / 後續"], [
        ("核心 API / Nginx / PostgreSQL", "已部署", "健康檢查可回傳 database=ssas"),
        ("Calibration 資料表與舊案匯入", "已完成", "範例 Site 已有 active v1、323,784 筆 aerialdata"),
        ("前端提交與 Job 輪詢", "已建置", "上傳、持久 Job、stage attempts 與完成狀態分離"),
        ("持久常駐 Job Worker", "已部署", "core.analysis_job lease/heartbeat；HTTP request 不跑長分析"),
        ("GPU", "不可用", "nvidia-smi 無法連線；目前僅可依賴 CPU 推論"),
        ("Project 完整流程", "已接線", "新 Run 仍需依案例執行端到端 QA，不能以舊案例結果代替"),
        ("Run Artifact API", "source 完成", "正式 API 重啟後以 live OpenAPI 與授權下載測試確認生效"),
        ("API Python 整併", "staged", "正式 unit 尚未切換到 earth 環境"),
    ], [2400, 2280, 4680])
    doc.add_heading("最低監控項目", level=2)
    add_bullets(doc, [
        "Nginx 與 ssas-api.service active 狀態、/api/health HTTP 200。",
        "PostgreSQL連線池、磁碟容量、trans 目錄成長與備份成功率。",
        "calibration_job 排隊時間、處理時間、failed 比率與殘留 processing 工作。",
        "Artifact 檔案存在性、checksum 漂移與不可讀路徑。",
        "port 8088 HLS playlist／segment 可讀性，以及 HTTPS build 的 VITE_STREAM_ORIGIN。",
        "CPU/GPU 推論時間、影片解碼錯誤與 FFmpeg 第一幀生成失敗。",
    ])
    doc.save(OUT / "AI-SSAS_系統架構手冊.docx")


def system_design_manual() -> None:
    doc = Document()
    configure(doc, "系統設計手冊")
    cover(doc, "系統設計手冊", "領域模型、關鍵流程、狀態機與設計決策", "AI-SSAS V1.5 現況與後續演進")
    contents(doc, [
        ("1. 設計目標", "準確、可追溯、版本化與多租戶隔離"),
        ("2. 領域模型", "會員、地點、校正、專案、Run 與報告"),
        ("3. 關鍵流程", "Site、上傳、Calibration 與分析"),
        ("4. 狀態與錯誤設計", "Job/版本狀態機、交易與冪等"),
        ("5. 非功能設計", "安全、效能、容量、可維護性"),
        ("6. 演進藍圖", "live Artifact API、端到端 QA、環境與容量驗證"),
    ])
    doc.add_heading("1. 設計目標與原則", level=1)
    add_table(doc, ["目標", "設計回應"], [
        ("資料可信", "關鍵結果保存來源、模型/公式版本、checksum、品質旗標與審核狀態"),
        ("結果可重現", "Processing Run、Calibration、Metric 與 Report 都採明確版本或 supersedes 關係"),
        ("多租戶隔離", "Site 隸屬 Workspace，所有讀寫由 membership 驗證"),
        ("大型資料可運行", "資料庫存中繼資料與查詢資料；影片/影像留在檔案儲存；大量 aerialdata 使用 COPY"),
        ("失敗安全", "新版本完成前不取代舊 active；狀態與 error_summary 可持久追蹤"),
        ("可漸進演進", "保留 legacy CLI 相容入口，但正式資料轉向 PostgreSQL 與 API"),
    ], [2100, 7260])
    add_callout(doc, "核心設計判斷", "Calibration 是一個不可變的版本單位：八個控制點、一組轉換矩陣、一個 aerialdata dataset 與一張 aerialmap 應共同被視為同一次校正結果。")

    page(doc, "2. 領域模型與責任邊界")
    add_flow(doc, ["Workspace / Site", "Calibration", "Project / Run", "Report"])
    add_table(doc, ["Aggregate", "責任", "不變條件"], [
        ("Workspace", "擁有成員與 Site 的安全邊界", "任何 Site 操作都需有效 membership"),
        ("Site", "地理位置、調查資訊與主攝影機入口", "casename 在 Workspace 內唯一；刪除採 archived"),
        ("Calibration", "把影像像素轉為鳥瞰與 WGS84", "每台 camera 僅一個 active；active 必須有完整 dataset"),
        ("Project", "一次調查/影片分析的業務容器", "綁定 Site 與使用的 Calibration 版本"),
        ("Processing Run", "一次可重現的分析執行", "保存參數、工具版本、狀態與 manifest"),
        ("Report", "跨 Run 彙整與可發布建議", "資料截止點、指標版本與輸出 Artifact 固定"),
    ], [1860, 3660, 3840])
    doc.add_heading("依賴方向", level=2)
    doc.add_paragraph("UI 只透過 API 存取領域資料；API 驗證請求與權限並建立狀態；Worker 執行重運算並發布結果；PostgreSQL 是關聯與狀態的唯一權威來源；檔案系統保存大物件，由 Artifact 提供間接引用。")

    page(doc, "3. 關鍵流程設計")
    doc.add_heading("建立 Site", level=2)
    add_flow(doc, ["表單驗證", "建立 site", "建立 camera", "audit_event"])
    doc.add_paragraph("Site 與主攝影機於同一資料庫交易建立。Site 透過 Workspace 決定資料所有權；建立者角色需為 owner、admin 或 analyst。")
    doc.add_heading("上傳參考影片", level=2)
    add_flow(doc, ["串流 .part", "SHA-256", "原子改名", "Artifact + Thumbnail"])
    doc.add_paragraph("API 限制副檔名與 MIME，串流寫入暫存檔並即時計算雜湊；非空且寫入成功後原子改名。FFmpeg 嘗試擷取第 0 幀；影片與縮圖各自註冊 Artifact。")
    doc.add_heading("建立 Calibration", level=2)
    add_flow(doc, ["驗證 8 點", "validating + queued", "geocord + COPY", "active + Artifact"])
    add_bullets(doc, [
        "API 驗證四個影像點與四個地理點皆不重合，並確認參考影片屬於相同 Site。",
        "version = max(version)+1，supersedes_id 指向送出當下的 active_calibration_id。",
        "Worker 建立暫存 mapping，批次匯入 PostgreSQL，並在最終交易中建立 dataset 與鳥瞰圖 Artifact。",
        "只有完整發佈成功才將舊版 superseded、新版 active、camera 指向新版；失敗則新版 rejected。",
    ])

    page(doc, "4. 狀態機、交易與錯誤處理")
    add_table(doc, ["物件", "主要狀態", "轉換規則"], [
        ("Calibration", "draft → validating → active / rejected；active → superseded", "active 前需八點完整及 ready 非空 dataset"),
        ("Calibration Job", "queued → processing → completed / failed / cancelled", "claim 使用列鎖；完成需 output_artifact_id"),
        ("Processing Run", "queued → processing → qa_required → approved；亦可 failed/cancelled", "各 run_stage 記錄嘗試次數與品質摘要"),
        ("Artifact", "available=true / false", "只存相對路徑；內容 API 再驗證 Workspace"),
    ], [1800, 3300, 4260])
    doc.add_heading("交易邊界", level=2)
    add_bullets(doc, [
        "建立 Calibration 與 Job 必須同一交易，避免有版本沒有工作或有工作沒有輸入。",
        "長時間 geocord 不放在 HTTP 交易中；HTTP 快速回傳 202，前端輪詢。",
        "大量 aerialdata 匯入與 active 切換在發布交易中完成；constraint trigger 於 commit 前檢查完整性。",
        "檔案先產生於暫存位置，再移動到版本化目的地；資料庫失敗時需清理由本次工作產生的檔案。",
    ])
    doc.add_heading("冪等與併發", level=2)
    doc.add_paragraph("calibration_job.calibration_id UNIQUE 防止同一版本重複建立工作；Worker 以 SKIP LOCKED 避免多執行者同時 claim。每次 UI 提交仍代表新版本，因此前端在處理中應禁止重複送出，未來 API 可增加 idempotency key。")

    page(doc, "5. 非功能性設計")
    add_table(doc, ["品質屬性", "現有機制", "建議門檻 / 後續"], [
        ("安全", "HttpOnly Cookie、同源 mutation、Workspace RBAC、路徑 containment", "加入 CSRF token/更完整 rate limit 與安全事件告警"),
        ("效能", "Nginx 串流、PostgreSQL COPY、PostGIS/GiST 與查詢索引", "為大型 Run 設容量測試與查詢 explain 基準"),
        ("可用性", "systemd restart-on-failure、durable analysis queue、lease 回收、舊 Calibration 保底", "驗證卡住工作回收與案例級重試"),
        ("可觀測", "Job 狀態、error_summary、audit_event、health endpoint", "增加集中式日誌、metrics、trace/request_id 串接"),
        ("可維護", "Schema 分區、migration、版本化產物、單一專案目錄", "補齊 API 分模組與測試矩陣；修復 JSX 型別 baseline"),
        ("可還原", "部署 rollback backups、資料與 Artifact checksum", "定期執行 PostgreSQL + trans 目錄一致還原演練"),
    ], [1800, 3780, 3780])
    doc.add_heading("容量與資料生命週期", level=2)
    doc.add_paragraph("影片、逐幀軌跡與 aerialdata 會主導容量。應針對 Workspace quota、Artifact retention_class、舊 Run/舊 Calibration 保存期、備份保留與冷儲存制定政策；在政策完成前不得以臨時清理破壞版本追溯。")

    page(doc, "6. 演進藍圖與驗收準則")
    add_table(doc, ["優先序", "項目", "完成定義"], [
        ("P0", "啟用 Run Artifact API", "管理者重啟 API；live OpenAPI 可見兩條 route；跨 Workspace、白名單、ETag 與路徑防護測試通過"),
        ("P0", "新 Run 端到端驗收", "上傳至 qa_required 全程完成；stage retry、HLS、八項指標、報告、manifest 與 audit 一致"),
        ("P1", "Calibration 管理 UI", "可檢視歷史版本、狀態、建立者、日期與手動切換/回復權限"),
        ("P1", "Artifact 管理與保留", "容量、retention、available 狀態、備份與還原流程有明確政策及稽核"),
        ("P2", "執行環境整併", "API 與分析統一 earth 環境，通過 healthcheck 後保留可回復 unit"),
        ("P2", "GPU 恢復", "驅動修復、nvidia-smi 正常、一幀 CUDA 推論成功後才啟用"),
    ], [1080, 2880, 5400])
    add_callout(doc, "正式驗收", "每項功能需同時驗證 UI、API、PostgreSQL 關聯、Artifact 實體檔案、權限隔離、失敗回復與操作紀錄，不能只以畫面顯示成功判定完成。", caution=True)
    doc.add_heading("設計決策紀錄建議", level=2)
    add_bullets(doc, [
        "對服務拓樸、資料保留、Calibration 回復、佇列技術與 GPU 啟用建立 ADR。",
        "每次 material implementation 或 deployment 變更同步更新 docs/CODEX_HANDOFF.md。",
        "Schema 變更一律新增 migration，不直接修改已部署 migration 的歷史語意。",
        "任何密碼、API Key、OAuth secret 或資料庫憑證只存於受保護設定，不寫入原始碼與手冊。",
    ])
    doc.save(OUT / "AI-SSAS_系統設計手冊.docx")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    database_manual()
    website_manual()
    system_arch_manual()
    system_design_manual()
    for path in sorted(OUT.glob("AI-SSAS_*.docx")):
        print(path)
