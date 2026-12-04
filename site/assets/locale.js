// Presentation only. API filters and observations keep their canonical units and ISO periods.
const number = new Intl.NumberFormat("vi-VN", {maximumFractionDigits: 6});
const verySmall = new Intl.NumberFormat("vi-VN", {maximumSignificantDigits: 6});
const day = new Intl.DateTimeFormat("vi-VN", {
  day:"2-digit", month:"2-digit", year:"numeric", timeZone:"Asia/Ho_Chi_Minh"
});
export const quarters = ["I", "II", "III", "IV"];
export const numeric = value => (typeof value==="number" || typeof value==="string" && value.trim()!=="") && Number.isFinite(Number(value));
export function fmt(value) {
  if (!numeric(value)) return "—";
  const n=Number(value);
  return n && Math.abs(n)<0.000001 ? verySmall.format(n) : number.format(n);
}
export function numberFilter(value) {
  const s=String(value??"").trim();
  if (!s) return "";
  if (!/^[+-]?(?:\d+|\d{1,3}(?:\.\d{3})+)(?:,\d+)?$/.test(s)) return null;
  const change=s.replaceAll(".","").replace(",",".");
  return Number.isFinite(Number(change))?change:null;
}
export function fold(value) {
  return String(value??"").toLocaleLowerCase("vi-VN").normalize("NFD")
    .replace(/\p{M}/gu,"").replaceAll("đ","d").trim();
}
export function periodLabel(value) {
  if (!value) return "—";
  const s=String(value);
  const interval=/^(\d{4}-\d{2}-\d{2})\/(\d{4}-\d{2}-\d{2})$/.exec(s);
  if (interval) return periodLabel(interval[1])+" – "+periodLabel(interval[2]);
  const q=/^(\d{4})[- ]?Q([1-4])$/i.exec(s);
  if (q) return "Quý "+quarters[Number(q[2])-1]+"/"+q[1];
  const m=/^(\d{4})-(\d{2})$/.exec(s);
  if (m) return m[2]+"/"+m[1];
  const date=/^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
  if (date) return date[3]+"/"+date[2]+"/"+date[1];
  if (/^\d{4}-\d{2}-\d{2}T.*(?:Z|[+-]\d{2}:?\d{2})$/i.test(s) && Number.isFinite(Date.parse(s))) return day.format(new Date(s));
  return s;
}
// Accept the local display formats as well as existing ISO links. Validate calendar dates strictly.
export function periodFilter(value) {
  const s=String(value??"").trim();
  if (!s || /^\d{4}$/.test(s)) return s;
  const q=/^qu[yý]\s+(IV|III|II|I|[1-4])\/(\d{4})$/i.exec(s);
  if (q) return q[2]+"-Q"+(quarters.indexOf(q[1].toUpperCase())+1||q[1]);
  if (/^\d{4}-?Q[1-4]$/i.test(s)) return s.toUpperCase().replace(/^(\d{4})Q/,"$1-Q");
  const local=/^(?:(\d{1,2})\/)?(\d{1,2})\/(\d{4})$/.exec(s);
  const iso=local ? [local[3],local[2].padStart(2,"0"),local[1]?.padStart(2,"0")].filter(Boolean).join("-") : s;
  const parts=/^(\d{4})-(\d{2})(?:-(\d{2}))?$/.exec(iso);
  if (!parts || +parts[2]<1 || +parts[2]>12) return null;
  const stamp=iso+(parts[3]?"":"-01")+"T00:00:00Z";
  const d=new Date(stamp);
  return Number.isFinite(d.getTime()) && d.toISOString().startsWith(iso) ? iso : null;
}

const labels = {
  frequency:{event:"Theo sự kiện",D:"Ngày",W:"Tuần",M:"Tháng",Q:"Quý",A:"Năm",S:"Nửa năm",E:"Theo sự kiện",daily:"Ngày",annual:"Năm",monthly:"Tháng",quarterly:"Quý"},
  unit:{"%":"%",x:"lần",VND:"đồng",USD:"USD","VND/USD":"đồng/USD","VND/share":"đồng/cổ phiếu",shares:"cổ phiếu","million_VND":"triệu đồng","million VND":"triệu đồng","billion VND":"tỷ đồng","trillion VND":"nghìn tỷ đồng","million USD":"triệu USD","constant VND":"đồng theo giá so sánh","million VND (2010 prices)":"triệu đồng theo giá năm 2010","index (2010=100)":"chỉ số (2010 = 100)","index (GEM native base)":"chỉ số theo kỳ gốc của GEM"},
  scope:{macro:"Kinh tế vĩ mô",banking_system:"Toàn hệ thống ngân hàng",standalone:"Riêng lẻ",consolidated:"Hợp nhất",security:"Theo mã chứng khoán",scope_unverified:"Chưa xác minh phạm vi BCTC"},
  method:{mean:"Trung bình cộng",median:"Trung vị",denominator_weighted_mean:"Bình quân gia quyền theo mẫu số",ratio_of_sums:"Tỷ số tổng tử số trên tổng mẫu số"},
  status:{UP_TO_DATE:"Đã cập nhật đến kỳ công bố",PUBLISHED_PENDING:"Đã công bố, đang chờ cập nhật",NOT_DUE:"Chưa đến kỳ công bố",SOURCE_DELAYED:"Nguồn công bố chậm",UPDATE_FAILED:"Cập nhật gặp lỗi",HISTORICAL_GAP:"Thiếu kỳ trong lịch sử",RIGHTS_BLOCKED:"Chờ xác minh quyền sử dụng",DEFERRED:"Tạm hoãn",UNVERIFIED:"Chưa đủ căn cứ đánh giá",CURRENT:"Còn trong ngưỡng theo dõi",DELAYED:"Độ trễ vượt ngưỡng theo dõi",STALE:"Đã quá hạn theo dõi",IRREGULAR:"Công bố không đều",VALIDATED:"Đã kiểm định",SOURCE_UNAVAILABLE:"Chưa có dữ liệu từ nguồn",HISTORICAL_EOD:"Giá cuối phiên",END_OF_DAY:"Giá cuối phiên"},
  publisher:{NSO:"Cục Thống kê",SBV:"Ngân hàng Nhà nước Việt Nam",ADB:"Ngân hàng Phát triển châu Á (ADB)",IMF:"Quỹ Tiền tệ Quốc tế (IMF)","World Bank":"Ngân hàng Thế giới","BIZMATH derived":"BIZMATH tính toán",WDI:"Ngân hàng Thế giới (WDI)",GEM:"Ngân hàng Thế giới (GEM)","Norges Bank":"Ngân hàng Trung ương Na Uy"},
  report:{issuer_document:"Tài liệu công bố của ngân hàng",regional_economic_outlook:"Triển vọng kinh tế khu vực",article_iv:"Báo cáo tham vấn Điều IV",socioeconomic_release:"Báo cáo kinh tế – xã hội",statistical_yearbook:"Niên giám thống kê",central_bank_annual_report:"Báo cáo thường niên ngân hàng trung ương",weekly_money_market:"Diễn biến thị trường tiền tệ tuần",monetary_policy_decision:"Quyết định chính sách tiền tệ",customer_interest_rates:"Lãi suất đối với khách hàng",country_economic_update:"Báo cáo cập nhật kinh tế quốc gia",macro_monitoring:"Báo cáo theo dõi kinh tế vĩ mô",issuer_disclosure_reference:"Tham chiếu công bố của tổ chức phát hành"},
  rights:{approved_source_reference:"Tham chiếu nguồn đã được duyệt",metadata_only:"Chỉ thông tin tài liệu",commercial_nso_open_data:"Dữ liệu mở của Cục Thống kê",commercial_cc_by:"Giấy phép ghi công CC BY",authenticated_team_reference_only:"Tra cứu nội bộ có xác thực"},
  reason:{document_locator_missing:"Thiếu vị trí số liệu trong tài liệu",missing_workbook_cell:"Ô dữ liệu nguồn để trống",preprovision_identity:"Cần đối chiếu lợi nhuận trước dự phòng",raw_trade_close_unverified:"Chưa xác minh giá đóng cửa giao dịch",share_basis_unverified:"Chưa xác minh cơ sở số cổ phiếu",pending_issuance_confirmation:"Chờ xác nhận phát hành cổ phiếu",invalid_session:"Phiên giao dịch không hợp lệ",missing_or_invalid_input:"Đầu vào thiếu hoặc không hợp lệ",average_earning_assets_missing:"Thiếu tài sản sinh lãi bình quân",reported_nim_missing:"Thiếu NIM do ngân hàng công bố",no_valid_sessions:"Chưa có phiên giao dịch hợp lệ",no_verified_publication:"Chưa xác minh thời điểm công bố",annual_eps_unverified:"Chưa xác minh EPS năm",later_year_date_unverified:"Chưa xác minh ngày công bố kỳ sau"}
};
export function term(group,value) {
  if (value==null || value==="") return "—";
  const key=group==="status"?String(value).toUpperCase():value;
  return labels[group]?.[key] ?? (["reason","status","scope","rights","report","method","frequency"].includes(group)?"Chưa phân loại":String(value));
}
export function amount(value,unit) {
  if (!numeric(value)) return "—";
  return fmt(value)+(unit==="%"?"%":unit?" "+term("unit",unit):"");
}
