/* =====================================================================
   BIZXMATH - Nền tảng dữ liệu vĩ mô + tài chính ngân hàng VN (27 mã)
   Target : Azure SQL Database (T-SQL), DB name gợi ý: bizxmath
   Phạm vi: ref | meta | stg | fin | mkt | macro | calc
   Đơn vị chuẩn: tiền = VND (giá, vốn hóa) hoặc TRIỆU VND (BCTC, theo báo cáo gốc)
   ===================================================================== */

-- ---------- 0. Schemas ----------
CREATE SCHEMA ref;   -- danh mục dùng chung
GO
CREATE SCHEMA meta;  -- nguồn, tài liệu, nhật ký pipeline, kiểm định
GO
CREATE SCHEMA stg;   -- bảng đệm nạp dữ liệu thô
GO
CREATE SCHEMA fin;   -- báo cáo tài chính ngân hàng
GO
CREATE SCHEMA mkt;   -- giá, số cổ phiếu, sự kiện doanh nghiệp
GO
CREATE SCHEMA macro; -- vĩ mô + hệ thống ngân hàng
GO
CREATE SCHEMA calc;  -- chỉ số tính toán, định giá, benchmark
GO

-- ---------- 1. REF ----------
CREATE TABLE ref.Bank (
    bank_id        SMALLINT IDENTITY(1,1) CONSTRAINT PK_Bank PRIMARY KEY,
    ticker         VARCHAR(10)    NOT NULL CONSTRAINT UQ_Bank_ticker UNIQUE,
    bank_name      NVARCHAR(200)  NOT NULL,
    short_name     NVARCHAR(50)   NULL,
    exchange       VARCHAR(10)    NULL,          -- HOSE / HNX / UPCOM
    bank_group     NVARCHAR(30)   NULL            -- 'Big4','Tư nhân lớn','Nhỏ'
        CONSTRAINT CK_Bank_group CHECK (bank_group IN (N'Big4', N'Tư nhân lớn', N'Nhỏ')),
    website_url    NVARCHAR(300)  NULL,
    ir_url         NVARCHAR(300)  NULL,
    listing_date   DATE           NULL,
    is_active      BIT            NOT NULL CONSTRAINT DF_Bank_active DEFAULT 1,
    valid_from     DATETIME2(0) GENERATED ALWAYS AS ROW START HIDDEN NOT NULL,
    valid_to       DATETIME2(0) GENERATED ALWAYS AS ROW END   HIDDEN NOT NULL,
    PERIOD FOR SYSTEM_TIME (valid_from, valid_to)
) WITH (SYSTEM_VERSIONING = ON (HISTORY_TABLE = ref.Bank_History));
GO

CREATE TABLE ref.Source (
    source_id    SMALLINT IDENTITY(1,1) CONSTRAINT PK_Source PRIMARY KEY,
    source_code  VARCHAR(30)   NOT NULL CONSTRAINT UQ_Source_code UNIQUE, -- WB, NSO, SBV, VIETSTOCK, DNSE, BANK_IR...
    source_name  NVARCHAR(200) NOT NULL,
    source_type  VARCHAR(15)   NOT NULL
        CONSTRAINT CK_Source_type CHECK (source_type IN ('API','CSV_XLSX','HTML','PDF_TEXT','PDF_SCAN','MANUAL')),
    base_url     NVARCHAR(300) NULL,
    license_note NVARCHAR(400) NULL   -- điều kiện tái sử dụng / công bố dữ liệu
);
GO

-- ---------- 2. META ----------
CREATE TABLE meta.SourceDocument (
    document_id     INT IDENTITY(1,1) CONSTRAINT PK_SourceDocument PRIMARY KEY,
    bank_id         SMALLINT NULL CONSTRAINT FK_Doc_Bank   REFERENCES ref.Bank(bank_id),
    source_id       SMALLINT NOT NULL CONSTRAINT FK_Doc_Source REFERENCES ref.Source(source_id),
    doc_type        VARCHAR(20) NOT NULL
        CONSTRAINT CK_Doc_type CHECK (doc_type IN
            ('BCTC_NAM','BCTC_QUY','BCTC_BAN_NIEN','THUYET_MINH','BCTN','IR_PRESENTATION','BAO_CAO_CAR','ANALYST','MACRO_PUB')),
    scope           VARCHAR(10) NULL CONSTRAINT CK_Doc_scope CHECK (scope IN ('HOP_NHAT','RIENG_LE')),
    fiscal_year     SMALLINT NOT NULL,
    fiscal_quarter  TINYINT  NULL CONSTRAINT CK_Doc_q CHECK (fiscal_quarter BETWEEN 1 AND 4), -- NULL = báo cáo năm
    period_end_date DATE     NULL,
    published_date  DATE     NULL,      -- ngày công bố: dùng chống look-ahead khi định giá
    title           NVARCHAR(300) NULL,
    issuer          NVARCHAR(200) NULL,
    original_url    NVARCHAR(600) NULL,
    pdf_blob_path   NVARCHAR(400) NULL, -- Blob: raw/<ticker>/<year>/...pdf
    ocr_blob_path   NVARCHAR(400) NULL, -- Blob: ocr/<ticker>/...md (MinerU)
    file_sha256     CHAR(64) NULL,
    page_count      INT NULL,
    ocr_engine      VARCHAR(30) NULL,   -- 'MinerU', 'pdf_text'...
    ocr_status      VARCHAR(12) NOT NULL CONSTRAINT DF_Doc_ocr DEFAULT 'PENDING'
        CONSTRAINT CK_Doc_ocr CHECK (ocr_status IN ('PENDING','OCR_DONE','PARSED','VERIFIED','FAILED')),
    created_at      DATETIME2(0) NOT NULL CONSTRAINT DF_Doc_created DEFAULT SYSUTCDATETIME()
);
GO
CREATE UNIQUE INDEX UX_Doc_hash ON meta.SourceDocument(file_sha256) WHERE file_sha256 IS NOT NULL;
CREATE INDEX IX_Doc_bank_period ON meta.SourceDocument(bank_id, fiscal_year, fiscal_quarter);
GO

CREATE TABLE meta.PipelineRun (
    run_id        BIGINT IDENTITY(1,1) CONSTRAINT PK_PipelineRun PRIMARY KEY,
    pipeline_name VARCHAR(60) NOT NULL,   -- 'prices_daily','macro_wb','ocr_load'...
    started_at    DATETIME2(0) NOT NULL CONSTRAINT DF_Run_start DEFAULT SYSUTCDATETIME(),
    ended_at      DATETIME2(0) NULL,
    status        VARCHAR(10) NOT NULL CONSTRAINT DF_Run_status DEFAULT 'RUNNING'
        CONSTRAINT CK_Run_status CHECK (status IN ('RUNNING','SUCCESS','PARTIAL','FAILED')),
    rows_read     INT NULL, rows_written INT NULL, rows_rejected INT NULL,
    data_through  DATE NULL,              -- phiên giao dịch / kỳ dữ liệu mới nhất đã nạp
    error_message NVARCHAR(2000) NULL
);
GO

CREATE TABLE meta.DataQualityIssue (
    issue_id   BIGINT IDENTITY(1,1) CONSTRAINT PK_DQ PRIMARY KEY,
    run_id     BIGINT NULL CONSTRAINT FK_DQ_Run REFERENCES meta.PipelineRun(run_id),
    table_name SYSNAME NOT NULL,
    record_key NVARCHAR(200) NOT NULL,    -- vd 'VCB|2025-12-31|TOTAL_ASSETS'
    rule_code  VARCHAR(40) NOT NULL,      -- OHLC_INVALID, UNIT_MISMATCH, DUP_KEY, OCR_LOWCONF, SUM_MISMATCH...
    severity   VARCHAR(8) NOT NULL CONSTRAINT CK_DQ_sev CHECK (severity IN ('INFO','WARN','ERROR')),
    detail     NVARCHAR(1000) NULL,
    is_resolved BIT NOT NULL CONSTRAINT DF_DQ_res DEFAULT 0,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_DQ_created DEFAULT SYSUTCDATETIME()
);
GO

-- ---------- 3. STG (khớp đúng cột file ALL_BANKS_daily_market_cap.csv) ----------
CREATE TABLE stg.DailyPriceRaw (
    [date]                  VARCHAR(12) NOT NULL,    -- định dạng M/D/YYYY trong file
    [open]                  DECIMAL(18,4) NULL,
    [high]                  DECIMAL(18,4) NULL,
    [low]                   DECIMAL(18,4) NULL,
    [close]                 DECIMAL(18,4) NULL,
    volume                  BIGINT NULL,
    symbol                  VARCHAR(10) NOT NULL,
    source_price            VARCHAR(20) NULL,
    ohlc_valid              VARCHAR(5) NULL,         -- 'True'/'False'
    registered_shares       BIGINT NULL,
    market_cap_vnd          FLOAT NULL,              -- SAI ĐƠN VỊ trong file, không nạp vào fact
    market_cap_billion_vnd  FLOAT NULL               -- SAI ĐƠN VỊ trong file, không nạp vào fact
);
GO

-- ---------- 4. MKT ----------
-- Giá lưu theo VND (file gốc tính theo nghìn đồng => nhân 1000 khi nạp)
CREATE TABLE mkt.DailyPrice (
    bank_id     SMALLINT NOT NULL CONSTRAINT FK_Price_Bank REFERENCES ref.Bank(bank_id),
    trade_date  DATE     NOT NULL,
    open_vnd    DECIMAL(18,2) NULL,
    high_vnd    DECIMAL(18,2) NULL,
    low_vnd     DECIMAL(18,2) NULL,
    close_vnd   DECIMAL(18,2) NOT NULL,   -- giá đóng cửa CHƯA điều chỉnh
    volume      BIGINT NULL,
    ohlc_valid  BIT NOT NULL CONSTRAINT DF_Price_valid DEFAULT 1,
    source_id   SMALLINT NOT NULL CONSTRAINT FK_Price_Source REFERENCES ref.Source(source_id),
    run_id      BIGINT NULL CONSTRAINT FK_Price_Run REFERENCES meta.PipelineRun(run_id),
    CONSTRAINT PK_DailyPrice PRIMARY KEY (bank_id, trade_date)
);
GO
CREATE INDEX IX_Price_date ON mkt.DailyPrice(trade_date) INCLUDE (bank_id, close_vnd, volume);
GO

-- Lịch sử số cổ phiếu theo ngày hiệu lực (Tấn yêu cầu riêng bảng này)
CREATE TABLE mkt.ShareCountHistory (
    bank_id        SMALLINT NOT NULL CONSTRAINT FK_Share_Bank REFERENCES ref.Bank(bank_id),
    effective_date DATE     NOT NULL,
    share_type     VARCHAR(12) NOT NULL
        CONSTRAINT CK_Share_type CHECK (share_type IN ('REGISTERED','OUTSTANDING','WEIGHTED_AVG')),
        -- REGISTERED  = cột registered_shares trong file giá
        -- OUTSTANDING = phát hành - cổ phiếu quỹ (B05/TCTD-HN)
    shares         BIGINT NOT NULL CONSTRAINT CK_Share_pos CHECK (shares > 0),
    source_id      SMALLINT NOT NULL CONSTRAINT FK_Share_Source REFERENCES ref.Source(source_id),
    document_id    INT NULL CONSTRAINT FK_Share_Doc REFERENCES meta.SourceDocument(document_id),
    CONSTRAINT PK_ShareCountHistory PRIMARY KEY (bank_id, share_type, effective_date)
);
GO

CREATE TABLE mkt.CorporateEvent (
    event_id    INT IDENTITY(1,1) CONSTRAINT PK_CorpEvent PRIMARY KEY,
    bank_id     SMALLINT NOT NULL CONSTRAINT FK_Event_Bank REFERENCES ref.Bank(bank_id),
    event_type  VARCHAR(20) NOT NULL
        CONSTRAINT CK_Event_type CHECK (event_type IN
          ('CASH_DIVIDEND','STOCK_DIVIDEND','BONUS_SHARES','RIGHTS_ISSUE','PRIVATE_PLACEMENT','ESOP','SPLIT','TREASURY','OTHER')),
    ex_date     DATE NULL,
    record_date DATE NULL,
    ratio       DECIMAL(18,8) NULL,      -- vd 0.15 = 15%
    amount_vnd_per_share DECIMAL(18,2) NULL,
    shares_delta BIGINT NULL,
    description NVARCHAR(500) NULL,
    source_id   SMALLINT NOT NULL CONSTRAINT FK_Event_Source REFERENCES ref.Source(source_id)
);
GO
CREATE INDEX IX_Event_bank_date ON mkt.CorporateEvent(bank_id, ex_date);
GO

-- ---------- 5. FIN ----------
-- Từ điển dòng báo cáo (B02 CĐKT, B03 KQKD, B04 LCTT, B05 thuyết minh, ngoại bảng)
CREATE TABLE fin.LineItem (
    line_item_id   INT IDENTITY(1,1) CONSTRAINT PK_LineItem PRIMARY KEY,
    statement      VARCHAR(8) NOT NULL
        CONSTRAINT CK_LI_stmt CHECK (statement IN ('B02','B03','B04','B05','OFF_BS')),
    item_code      VARCHAR(20) NULL,                 -- STT / mã số (I, II, 1, 01...)
    name_vi        NVARCHAR(300) NOT NULL,
    name_en        NVARCHAR(300) NULL,
    parent_id      INT NULL CONSTRAINT FK_LI_parent REFERENCES fin.LineItem(line_item_id),
    standard_code  VARCHAR(40) NULL                  -- map sang chỉ tiêu chuẩn (vd TOTAL_ASSETS)
);
GO
CREATE INDEX IX_LI_std ON fin.LineItem(standard_code) WHERE standard_code IS NOT NULL;
GO

-- Dạng DÀI: mọi số liệu OCR đúng như báo cáo, có truy vết trang/độ tin cậy
CREATE TABLE fin.StatementValue (
    statement_value_id BIGINT IDENTITY(1,1) CONSTRAINT PK_StmtValue PRIMARY KEY,
    bank_id        SMALLINT NOT NULL CONSTRAINT FK_SV_Bank REFERENCES ref.Bank(bank_id),
    document_id    INT NOT NULL CONSTRAINT FK_SV_Doc REFERENCES meta.SourceDocument(document_id),
    line_item_id   INT NOT NULL CONSTRAINT FK_SV_LI  REFERENCES fin.LineItem(line_item_id),
    period_end_date DATE NOT NULL,
    period_type    CHAR(1) NOT NULL CONSTRAINT CK_SV_pt CHECK (period_type IN ('A','H','Q')),
    is_comparative BIT NOT NULL CONSTRAINT DF_SV_cmp DEFAULT 0, -- cột số so sánh năm trước trong cùng báo cáo
    value_million_vnd DECIMAL(24,3) NULL,
    as_reported_label NVARCHAR(300) NULL,
    page_no        INT NULL,
    ocr_confidence DECIMAL(5,4) NULL,
    is_verified    BIT NOT NULL CONSTRAINT DF_SV_ver DEFAULT 0,
    CONSTRAINT UQ_SV UNIQUE (document_id, line_item_id, period_end_date, is_comparative)
);
GO
CREATE INDEX IX_SV_lookup ON fin.StatementValue(bank_id, period_end_date, line_item_id) INCLUDE (value_million_vnd);
GO

-- Dạng RỘNG chuẩn hóa: 1 dòng / ngân hàng / kỳ / phạm vi (nhóm trường theo Tấn)
CREATE TABLE fin.BankFinancial (
    bank_id        SMALLINT NOT NULL CONSTRAINT FK_BF_Bank REFERENCES ref.Bank(bank_id),
    period_end_date DATE NOT NULL,
    period_type    CHAR(1) NOT NULL CONSTRAINT CK_BF_pt CHECK (period_type IN ('A','H','Q')),
    scope          VARCHAR(10) NOT NULL CONSTRAINT DF_BF_scope DEFAULT 'HOP_NHAT'
        CONSTRAINT CK_BF_scope CHECK (scope IN ('HOP_NHAT','RIENG_LE')),
    document_id    INT NOT NULL CONSTRAINT FK_BF_Doc REFERENCES meta.SourceDocument(document_id),
    published_date DATE NULL,                 -- copy từ tài liệu để định giá không nhìn trước tương lai
    -- Quy mô & vốn (triệu VND)
    total_assets BIGINT NULL, total_liabilities BIGINT NULL, total_equity BIGINT NULL,
    parent_equity BIGINT NULL, minority_interest BIGINT NULL, charter_capital BIGINT NULL,
    -- Cho vay
    loans_gross BIGINT NULL, loan_loss_reserve BIGINT NULL, loans_net BIGINT NULL,
    -- Huy động
    customer_deposits BIGINT NULL, demand_deposits BIGINT NULL, term_deposits BIGINT NULL, valuable_papers_issued BIGINT NULL,
    -- Thu nhập
    interest_income BIGINT NULL, interest_expense BIGINT NULL, net_interest_income BIGINT NULL,
    net_fee_income BIGINT NULL, non_interest_income BIGINT NULL, total_operating_income BIGINT NULL,
    -- Chi phí & lợi nhuận
    operating_expense BIGINT NULL, credit_provision_expense BIGINT NULL,
    profit_before_tax BIGINT NULL, profit_after_tax BIGINT NULL, npatmi BIGINT NULL,
    -- Chất lượng tài sản
    debt_group_1 BIGINT NULL, debt_group_2 BIGINT NULL, debt_group_3 BIGINT NULL, debt_group_4 BIGINT NULL, debt_group_5 BIGINT NULL,
    npl_amount AS (ISNULL(debt_group_3,0)+ISNULL(debt_group_4,0)+ISNULL(debt_group_5,0)) PERSISTED,
    loan_loss_reserve_balance BIGINT NULL,
    -- Chuyên sâu
    interest_earning_assets BIGINT NULL, avg_interest_earning_assets BIGINT NULL,
    car_ratio DECIMAL(9,6) NULL, car_scope NVARCHAR(100) NULL,
    -- Cổ phiếu (đơn vị: cổ phiếu)
    shares_outstanding BIGINT NULL, weighted_avg_shares BIGINT NULL, eps_reported DECIMAL(18,2) NULL,
    -- Kiểm soát
    is_verified BIT NOT NULL CONSTRAINT DF_BF_ver DEFAULT 0,
    note NVARCHAR(500) NULL,
    valid_from DATETIME2(0) GENERATED ALWAYS AS ROW START HIDDEN NOT NULL,
    valid_to   DATETIME2(0) GENERATED ALWAYS AS ROW END   HIDDEN NOT NULL,
    PERIOD FOR SYSTEM_TIME (valid_from, valid_to),
    CONSTRAINT PK_BankFinancial PRIMARY KEY (bank_id, period_end_date, period_type, scope)
) WITH (SYSTEM_VERSIONING = ON (HISTORY_TABLE = fin.BankFinancial_History));
GO

CREATE TABLE fin.DepositRate (
    bank_id        SMALLINT NOT NULL CONSTRAINT FK_DR_Bank REFERENCES ref.Bank(bank_id),
    effective_date DATE NOT NULL,
    tenor_months   TINYINT NOT NULL,           -- 0 = không kỳ hạn
    channel        VARCHAR(8) NOT NULL CONSTRAINT CK_DR_ch CHECK (channel IN ('ONLINE','COUNTER')),
    rate_pct       DECIMAL(6,3) NOT NULL,
    source_id      SMALLINT NOT NULL CONSTRAINT FK_DR_Source REFERENCES ref.Source(source_id),
    CONSTRAINT PK_DepositRate PRIMARY KEY (bank_id, effective_date, tenor_months, channel)
);
GO

-- ---------- 6. MACRO ----------
CREATE TABLE macro.Indicator (
    indicator_id   INT IDENTITY(1,1) CONSTRAINT PK_Indicator PRIMARY KEY,
    code           VARCHAR(40) NOT NULL CONSTRAINT UQ_Indicator_code UNIQUE, -- GDP_GROWTH, CPI_YOY, POLICY_RATE_REFI, FX_USDVND_CENTRAL...
    name_vi        NVARCHAR(200) NOT NULL,
    name_en        NVARCHAR(200) NULL,
    category       VARCHAR(20) NOT NULL
        CONSTRAINT CK_Ind_cat CHECK (category IN ('GROWTH','INFLATION','RATE','FX','CREDIT','DEPOSIT','MONEY','NPL_SYSTEM','TRADE','OTHER')),
    unit           NVARCHAR(30) NOT NULL,      -- '%', 'tỷ VND', 'VND/USD', 'USD'...
    frequency      CHAR(1) NOT NULL CONSTRAINT CK_Ind_freq CHECK (frequency IN ('D','M','Q','A')),
    priority       VARCHAR(6) NOT NULL CONSTRAINT DF_Ind_pri DEFAULT 'CORE' CONSTRAINT CK_Ind_pri CHECK (priority IN ('CORE','EXTRA')),
    definition     NVARCHAR(1000) NULL,
    default_source_id SMALLINT NULL CONSTRAINT FK_Ind_Source REFERENCES ref.Source(source_id)
);
GO

CREATE TABLE macro.Observation (
    indicator_id   INT NOT NULL CONSTRAINT FK_Obs_Ind REFERENCES macro.Indicator(indicator_id),
    series_key     VARCHAR(30) NOT NULL CONSTRAINT DF_Obs_key DEFAULT 'ALL',  -- kỳ hạn liên NH: 'ON','1W','1M'...
    period_end_date DATE NOT NULL,
    value          DECIMAL(28,8) NULL,
    is_estimate    BIT NOT NULL CONSTRAINT DF_Obs_est DEFAULT 0,
    source_id      SMALLINT NOT NULL CONSTRAINT FK_Obs_Source REFERENCES ref.Source(source_id),
    retrieved_at   DATETIME2(0) NOT NULL CONSTRAINT DF_Obs_ret DEFAULT SYSUTCDATETIME(),
    run_id         BIGINT NULL CONSTRAINT FK_Obs_Run REFERENCES meta.PipelineRun(run_id),
    valid_from DATETIME2(0) GENERATED ALWAYS AS ROW START HIDDEN NOT NULL,
    valid_to   DATETIME2(0) GENERATED ALWAYS AS ROW END   HIDDEN NOT NULL,
    PERIOD FOR SYSTEM_TIME (valid_from, valid_to),
    CONSTRAINT PK_Observation PRIMARY KEY (indicator_id, series_key, period_end_date)
) WITH (SYSTEM_VERSIONING = ON (HISTORY_TABLE = macro.Observation_History));
GO

-- ---------- 7. CALC ----------
CREATE TABLE calc.MetricDefinition (
    metric_id    SMALLINT IDENTITY(1,1) CONSTRAINT PK_Metric PRIMARY KEY,
    metric_code  VARCHAR(30) NOT NULL CONSTRAINT UQ_Metric_code UNIQUE, -- ROA, ROE, NIM, CASA, NPL, CIR, LLR, LDR, CAR, PB, PE, ASSET_GROWTH...
    name_vi      NVARCHAR(150) NOT NULL,
    unit         VARCHAR(10) NOT NULL,
    formula_text NVARCHAR(600) NOT NULL,   -- công thức đọc được
    input_note   NVARCHAR(600) NULL,
    higher_is_better BIT NULL,             -- phục vụ radar/heatmap (NPL, P/B = 0)
    formula_version SMALLINT NOT NULL CONSTRAINT DF_Metric_ver DEFAULT 1
);
GO

CREATE TABLE calc.BankMetric (
    bank_id         SMALLINT NOT NULL CONSTRAINT FK_BM_Bank REFERENCES ref.Bank(bank_id),
    period_end_date DATE NOT NULL,
    period_type     CHAR(1) NOT NULL,
    metric_id       SMALLINT NOT NULL CONSTRAINT FK_BM_Metric REFERENCES calc.MetricDefinition(metric_id),
    value           DECIMAL(20,8) NULL,
    status          VARCHAR(12) NOT NULL CONSTRAINT DF_BM_status DEFAULT 'OK'
        CONSTRAINT CK_BM_status CHECK (status IN ('OK','MISSING_INPUT','NOT_APPLICABLE')),
    missing_reason  NVARCHAR(300) NULL,
    published_date  DATE NULL,
    formula_version SMALLINT NOT NULL,
    computed_at     DATETIME2(0) NOT NULL CONSTRAINT DF_BM_at DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_BankMetric PRIMARY KEY (bank_id, period_end_date, period_type, metric_id)
);
GO

CREATE TABLE calc.ValuationDaily (
    bank_id         SMALLINT NOT NULL CONSTRAINT FK_VD_Bank REFERENCES ref.Bank(bank_id),
    trade_date      DATE NOT NULL,
    close_vnd       DECIMAL(18,2) NOT NULL,
    shares_used     BIGINT NULL,
    share_type_used VARCHAR(12) NULL,
    market_cap_vnd  DECIMAL(28,2) NULL,
    bvps_vnd        DECIMAL(18,2) NULL,
    eps_ttm_vnd     DECIMAL(18,2) NULL,
    pb              DECIMAL(12,4) NULL,
    pe              DECIMAL(12,4) NULL,
    fin_period_end_used DATE NULL,        -- kỳ BCTC gần nhất ĐÃ CÔNG BỐ tại trade_date
    fin_published_used  DATE NULL,
    status          VARCHAR(14) NOT NULL CONSTRAINT DF_VD_status DEFAULT 'OK'
        CONSTRAINT CK_VD_status CHECK (status IN ('OK','NO_SHARES','NO_FINANCIALS','PARTIAL')),
    status_reason   NVARCHAR(300) NULL,
    CONSTRAINT PK_ValuationDaily PRIMARY KEY (bank_id, trade_date)
);
GO
CREATE INDEX IX_VD_date ON calc.ValuationDaily(trade_date) INCLUDE (bank_id, pb, pe, market_cap_vnd);
GO

-- Chỉ số đại diện ngành + mốc so sánh (trung bình/trung vị, n mã hợp lệ)
CREATE TABLE calc.IndustryBenchmark (
    as_of_date      DATE NOT NULL,
    period_type     CHAR(1) NOT NULL,        -- 'D' (định giá theo ngày), 'Q', 'A'
    metric_id       SMALLINT NOT NULL CONSTRAINT FK_IB_Metric REFERENCES calc.MetricDefinition(metric_id),
    bank_group      NVARCHAR(30) NOT NULL CONSTRAINT DF_IB_grp DEFAULT N'ALL',
    mean_value      DECIMAL(20,8) NULL,
    median_value    DECIMAL(20,8) NULL,
    min_value       DECIMAL(20,8) NULL,
    max_value       DECIMAL(20,8) NULL,
    n_valid         SMALLINT NOT NULL,
    n_total         SMALLINT NOT NULL,       -- hiển thị "trung vị P/B của 21/27 mã"
    CONSTRAINT PK_IndustryBenchmark PRIMARY KEY (as_of_date, period_type, metric_id, bank_group)
);
GO

-- ---------- 8. VIEWS / FUNCTIONS cho platform ----------
-- Giá + số cổ phiếu hiệu lực tại phiên (REGISTERED) => vốn hóa theo VND
CREATE VIEW mkt.vw_DailyMarketCap AS
SELECT p.bank_id, b.ticker, p.trade_date, p.close_vnd, p.volume,
       s.shares AS registered_shares,
       CAST(p.close_vnd AS DECIMAL(38,2)) * s.shares AS market_cap_vnd
FROM mkt.DailyPrice p
JOIN ref.Bank b ON b.bank_id = p.bank_id
OUTER APPLY (SELECT TOP (1) h.shares
             FROM mkt.ShareCountHistory h
             WHERE h.bank_id = p.bank_id AND h.share_type = 'REGISTERED'
               AND h.effective_date <= p.trade_date
             ORDER BY h.effective_date DESC) s;
GO

-- Chỉ số tài chính mới nhất ĐÃ CÔNG BỐ tại một ngày + định giá cùng ngày (Stock Screener)
CREATE FUNCTION calc.fn_Screener (@asof DATE)
RETURNS TABLE
AS RETURN
WITH latest_val AS (
    SELECT v.*, ROW_NUMBER() OVER (PARTITION BY v.bank_id ORDER BY v.trade_date DESC) AS rn
    FROM calc.ValuationDaily v
    WHERE v.trade_date <= @asof
),
latest_metric AS (
    SELECT m.bank_id, d.metric_code, m.value,
           ROW_NUMBER() OVER (PARTITION BY m.bank_id, m.metric_id
                              ORDER BY m.period_end_date DESC) AS rn
    FROM calc.BankMetric m
    JOIN calc.MetricDefinition d ON d.metric_id = m.metric_id
    WHERE m.status = 'OK' AND m.published_date <= @asof
)
SELECT b.ticker, b.bank_name, b.bank_group,
       v.trade_date, v.close_vnd, v.market_cap_vnd, v.pb, v.pe,
       MAX(CASE WHEN lm.metric_code = 'ROE'  THEN lm.value END) AS roe,
       MAX(CASE WHEN lm.metric_code = 'ROA'  THEN lm.value END) AS roa,
       MAX(CASE WHEN lm.metric_code = 'NIM'  THEN lm.value END) AS nim,
       MAX(CASE WHEN lm.metric_code = 'CASA' THEN lm.value END) AS casa,
       MAX(CASE WHEN lm.metric_code = 'NPL'  THEN lm.value END) AS npl,
       MAX(CASE WHEN lm.metric_code = 'CIR'  THEN lm.value END) AS cir
FROM ref.Bank b
LEFT JOIN latest_val v ON v.bank_id = b.bank_id AND v.rn = 1
LEFT JOIN latest_metric lm ON lm.bank_id = b.bank_id AND lm.rn = 1
GROUP BY b.ticker, b.bank_name, b.bank_group, v.trade_date, v.close_vnd, v.market_cap_vnd, v.pb, v.pe;
GO

-- ---------- 9. Nạp file giá (idempotent; chạy lại không nhân đôi) ----------
CREATE PROCEDURE mkt.usp_LoadDailyPriceFromStaging
    @run_id BIGINT = NULL,
    @source_code VARCHAR(30) = 'DNSE'
AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @src SMALLINT = (SELECT source_id FROM ref.Source WHERE source_code = @source_code);
    IF @src IS NULL THROW 50001, 'Source code chưa có trong ref.Source', 1;

    -- 1) Mã không có trong ref.Bank -> ghi lỗi chất lượng
    INSERT meta.DataQualityIssue(run_id, table_name, record_key, rule_code, severity, detail)
    SELECT DISTINCT @run_id, 'stg.DailyPriceRaw', r.symbol, 'UNKNOWN_TICKER', 'ERROR', N'Mã chưa có trong ref.Bank'
    FROM stg.DailyPriceRaw r
    LEFT JOIN ref.Bank b ON b.ticker = r.symbol
    WHERE b.bank_id IS NULL;

    -- 2) Chuẩn hóa: ngày M/D/YYYY, giá nghìn đồng -> VND
    ;WITH clean AS (
        SELECT b.bank_id,
               TRY_CONVERT(DATE, r.[date], 101) AS trade_date,
               r.[open]*1000 AS o, r.high*1000 AS h, r.low*1000 AS l, r.[close]*1000 AS c,
               r.volume,
               CASE WHEN LOWER(r.ohlc_valid) = 'true' THEN 1 ELSE 0 END AS ohlc_valid
        FROM stg.DailyPriceRaw r
        JOIN ref.Bank b ON b.ticker = r.symbol
    )
    MERGE mkt.DailyPrice AS t
    USING (SELECT * FROM clean WHERE trade_date IS NOT NULL AND c IS NOT NULL) AS s
       ON t.bank_id = s.bank_id AND t.trade_date = s.trade_date
    WHEN MATCHED AND (t.close_vnd <> s.c OR ISNULL(t.volume,-1) <> ISNULL(s.volume,-1)) THEN
        UPDATE SET open_vnd = s.o, high_vnd = s.h, low_vnd = s.l, close_vnd = s.c,
                   volume = s.volume, ohlc_valid = s.ohlc_valid, run_id = @run_id
    WHEN NOT MATCHED THEN
        INSERT (bank_id, trade_date, open_vnd, high_vnd, low_vnd, close_vnd, volume, ohlc_valid, source_id, run_id)
        VALUES (s.bank_id, s.trade_date, s.o, s.h, s.l, s.c, s.volume, s.ohlc_valid, @src, @run_id);

    -- 3) Suy ra lịch sử số cổ phiếu (chỉ giữ ngày số cổ phiếu THAY ĐỔI)
    ;WITH x AS (
        SELECT b.bank_id, TRY_CONVERT(DATE, r.[date], 101) AS d, r.registered_shares AS sh,
               LAG(r.registered_shares) OVER (PARTITION BY r.symbol ORDER BY TRY_CONVERT(DATE, r.[date], 101)) AS prev_sh
        FROM stg.DailyPriceRaw r JOIN ref.Bank b ON b.ticker = r.symbol
        WHERE r.registered_shares > 0
    )
    INSERT mkt.ShareCountHistory(bank_id, effective_date, share_type, shares, source_id)
    SELECT x.bank_id, x.d, 'REGISTERED', x.sh, @src
    FROM x
    WHERE (x.prev_sh IS NULL OR x.prev_sh <> x.sh)
      AND NOT EXISTS (SELECT 1 FROM mkt.ShareCountHistory h
                      WHERE h.bank_id = x.bank_id AND h.share_type = 'REGISTERED' AND h.effective_date = x.d);

    -- 4) Ghi cảnh báo OHLC không hợp lệ
    INSERT meta.DataQualityIssue(run_id, table_name, record_key, rule_code, severity, detail)
    SELECT @run_id, 'mkt.DailyPrice', CONCAT(b.ticker,'|',CONVERT(VARCHAR(10),p.trade_date,23)), 'OHLC_INVALID', 'WARN', N'ohlc_valid = 0 trong file nguồn'
    FROM mkt.DailyPrice p JOIN ref.Bank b ON b.bank_id = p.bank_id
    WHERE p.ohlc_valid = 0 AND p.run_id = @run_id;
END;
GO

-- ---------- 10. Seed dữ liệu danh mục ----------
INSERT ref.Source (source_code, source_name, source_type, base_url) VALUES
 ('DNSE',      N'DNSE (giá lịch sử)',                   'API',       'https://www.dnse.com.vn'),
 ('VIETSTOCK', N'Vietstock Finance',                    'HTML',      'https://finance.vietstock.vn'),
 ('BANK_IR',   N'Website / IR ngân hàng',               'PDF_TEXT',  NULL),
 ('MINERU',    N'MinerU OCR (từ PDF scan)',             'PDF_SCAN',  NULL),
 ('WB',        N'World Bank WDI',                       'API',       'https://data.worldbank.org'),
 ('NSO',       N'Cục Thống kê (PX-Web)',                'API',       'https://pxweb.nso.gov.vn'),
 ('SBV',       N'Ngân hàng Nhà nước',                   'HTML',      'https://sbv.gov.vn'),
 ('IMF',       N'IMF / DBnomics',                       'API',       'https://db.nomics.world'),
 ('VNSTOCK',   N'thư viện vnstock',                     'API',       'https://www.vnstocks.com');
GO

INSERT ref.Bank (ticker, bank_name, bank_group) VALUES
 ('VCB',N'Ngân hàng TMCP Ngoại thương Việt Nam',N'Big4'),
 ('CTG',N'Ngân hàng TMCP Công thương Việt Nam',N'Big4'),
 ('BID',N'Ngân hàng TMCP Đầu tư và Phát triển Việt Nam',N'Big4'),
 ('TCB',N'Ngân hàng TMCP Kỹ thương Việt Nam',N'Tư nhân lớn'),
 ('VPB',N'Ngân hàng TMCP Việt Nam Thịnh Vượng',N'Tư nhân lớn'),
 ('MBB',N'Ngân hàng TMCP Quân đội',N'Tư nhân lớn'),
 ('ACB',N'Ngân hàng TMCP Á Châu',N'Tư nhân lớn'),
 ('HDB',N'Ngân hàng TMCP Phát triển TP.HCM',N'Tư nhân lớn'),
 ('SHB',N'Ngân hàng TMCP Sài Gòn - Hà Nội',N'Tư nhân lớn'),
 ('STB',N'Ngân hàng TMCP Sài Gòn Thương Tín',N'Tư nhân lớn'),
 ('VIB',N'Ngân hàng TMCP Quốc tế Việt Nam',N'Tư nhân lớn'),
 ('TPB',N'Ngân hàng TMCP Tiên Phong',N'Tư nhân lớn'),
 ('MSB',N'Ngân hàng TMCP Hàng Hải Việt Nam',N'Tư nhân lớn'),
 ('LPB',N'Ngân hàng TMCP Lộc Phát Việt Nam',N'Tư nhân lớn'),
 ('SSB',N'Ngân hàng TMCP Đông Nam Á',N'Tư nhân lớn'),
 ('OCB',N'Ngân hàng TMCP Phương Đông',N'Tư nhân lớn'),
 ('EIB',N'Ngân hàng TMCP Xuất nhập khẩu Việt Nam',N'Tư nhân lớn'),
 ('NAB',N'Ngân hàng TMCP Nam Á',N'Nhỏ'),
 ('NVB',N'Ngân hàng TMCP Quốc Dân',N'Nhỏ'),
 ('ABB',N'Ngân hàng TMCP An Bình',N'Nhỏ'),
 ('BAB',N'Ngân hàng TMCP Bắc Á',N'Nhỏ'),
 ('VBB',N'Ngân hàng TMCP Việt Nam Thương Tín',N'Nhỏ'),
 ('VAB',N'Ngân hàng TMCP Việt Á',N'Nhỏ'),
 ('KLB',N'Ngân hàng TMCP Kiên Long',N'Nhỏ'),
 ('PGB',N'Ngân hàng TMCP Thịnh vượng và Phát triển (PGBank)',N'Nhỏ'),
 ('BVB',N'Ngân hàng TMCP Bản Việt',N'Nhỏ'),
 ('SGB',N'Ngân hàng TMCP Sài Gòn Công Thương',N'Nhỏ');
GO

INSERT calc.MetricDefinition (metric_code, name_vi, unit, formula_text, higher_is_better) VALUES
 ('ROA',  N'Tỷ suất sinh lời trên tài sản',  '%', N'LNST / tổng tài sản bình quân', 1),
 ('ROE',  N'Tỷ suất sinh lời trên vốn CSH',  '%', N'NPATMI / vốn CSH thuộc cổ đông mẹ bình quân', 1),
 ('NIM',  N'Biên lãi ròng',                  '%', N'Thu nhập lãi thuần / tài sản sinh lãi bình quân', 1),
 ('CASA', N'Tỷ lệ tiền gửi không kỳ hạn',    '%', N'Tiền gửi không kỳ hạn / tổng tiền gửi khách hàng', 1),
 ('NPL',  N'Tỷ lệ nợ xấu',                   '%', N'Nợ nhóm 3-5 / dư nợ cho vay khách hàng', 0),
 ('LLR',  N'Bao phủ nợ xấu',                 '%', N'Dự phòng rủi ro cho vay / nợ nhóm 3-5', 1),
 ('CIR',  N'Chi phí / thu nhập hoạt động',   '%', N'Chi phí hoạt động / tổng thu nhập hoạt động', 0),
 ('LDR',  N'Cho vay / tiền gửi khách hàng',  '%', N'Cho vay khách hàng / tiền gửi khách hàng (tính từ BCTC)', NULL),
 ('CAR',  N'Hệ số an toàn vốn',              '%', N'Theo số công bố của ngân hàng', 1),
 ('ASSET_GROWTH', N'Tăng trưởng tài sản',    '%', N'Tổng tài sản kỳ này / kỳ trước - 1', 1),
 ('LOAN_GROWTH',  N'Tăng trưởng cho vay',    '%', N'Cho vay KH kỳ này / kỳ trước - 1', 1),
 ('DEPOSIT_GROWTH',N'Tăng trưởng tiền gửi',  '%', N'Tiền gửi KH kỳ này / kỳ trước - 1', 1),
 ('PROFIT_GROWTH',N'Tăng trưởng lợi nhuận',  '%', N'NPATMI kỳ này / kỳ trước - 1', 1),
 ('EPS',  N'Lãi cơ bản trên cổ phiếu',       'VND', N'NPATMI / số CP bình quân gia quyền', 1),
 ('BVPS', N'Giá trị sổ sách / cổ phiếu',     'VND', N'Vốn CSH cổ đông mẹ / số CP đang lưu hành', 1),
 ('PB',   N'Giá / giá trị sổ sách',          'x', N'Giá đóng cửa / BVPS', 0),
 ('PE',   N'Giá / thu nhập',                 'x', N'Giá đóng cửa / EPS 4 quý gần nhất', 0);
GO

-- ---------- 11. Phân quyền gợi ý (Entra ID / managed identity) ----------
-- CREATE USER [func-bizxmath-etl] FROM EXTERNAL PROVIDER;
-- ALTER ROLE db_datawriter ADD MEMBER [func-bizxmath-etl];
-- GRANT EXECUTE ON SCHEMA::mkt TO [func-bizxmath-etl];
-- CREATE USER [app-bizxmath-web] FROM EXTERNAL PROVIDER;
-- GRANT SELECT ON SCHEMA::calc TO [app-bizxmath-web];
-- GRANT SELECT ON SCHEMA::mkt  TO [app-bizxmath-web];
-- GRANT SELECT ON SCHEMA::macro TO [app-bizxmath-web];
-- GRANT SELECT ON SCHEMA::ref  TO [app-bizxmath-web];
