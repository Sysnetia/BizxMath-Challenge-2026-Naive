#!/usr/bin/env bash
# Chạy trong Azure Cloud Shell (Bash) - đã đăng nhập sẵn.
# Trước khi chạy: Upload file bizxmath_azure_sql_schema.sql vào Cloud Shell (nút Upload/Manage files).
set -euo pipefail

SUB="1150370c-655f-47ce-be94-b3ba9e3c21d4"   # Azure for Students
RG="rg-bizmath"
LOC="malaysiawest"
SUF="$(openssl rand -hex 3)"                  # tên server/storage phải duy nhất toàn cầu
SQL="bizmath-sql-$SUF"
DB="bizmath"
ST="bizmathst$SUF"
ADMIN="bizmathadmin"
PASS="$(openssl rand -base64 18 | tr -d '=+/')Aa1#"
SCHEMA="${1:-$HOME/bizxmath_azure_sql_schema.sql}"

az account set --subscription "$SUB"

echo ">> 1/6 Resource group"
az group create -n "$RG" -l "$LOC" -o none

echo ">> 2/6 SQL server"
az sql server create -g "$RG" -n "$SQL" -l "$LOC" -u "$ADMIN" -p "$PASS" -o none

echo ">> 3/6 Firewall (IP hiện tại + dịch vụ Azure)"
MYIP="$(curl -s https://api.ipify.org)"
az sql server firewall-rule create -g "$RG" -s "$SQL" -n my-ip     --start-ip-address "$MYIP" --end-ip-address "$MYIP" -o none
az sql server firewall-rule create -g "$RG" -s "$SQL" -n AllowAzure --start-ip-address 0.0.0.0 --end-ip-address 0.0.0.0 -o none

echo ">> 4/6 Database serverless (tự tạm dừng sau 60 phút để tiết kiệm credit)"
az sql db create -g "$RG" -s "$SQL" -n "$DB" \
  --edition GeneralPurpose --family Gen5 --capacity 1 --compute-model Serverless \
  --min-capacity 0.5 --auto-pause-delay 60 --max-size 5GB \
  --backup-storage-redundancy Local -o none

echo ">> 5/6 Storage (Blob) cho PDF / OCR / export"
az storage account create -g "$RG" -n "$ST" -l "$LOC" --sku Standard_LRS --kind StorageV2 \
  --allow-blob-public-access false --min-tls-version TLS1_2 -o none
for c in raw ocr exports; do
  az storage container create --account-name "$ST" --name "$c" --auth-mode key -o none
done

echo ">> 6/6 Nạp schema"
if [ -f "$SCHEMA" ] && command -v sqlcmd >/dev/null 2>&1; then
  sqlcmd -S "$SQL.database.windows.net" -d "$DB" -U "$ADMIN" -P "$PASS" -b -i "$SCHEMA"
  echo "Schema đã nạp."
else
  echo "Bỏ qua: không thấy file schema ($SCHEMA) hoặc sqlcmd. Nạp thủ công bằng Query editor / Azure Data Studio."
fi

umask 077
cat > "$HOME/bizmath_credentials.txt" <<CRED
server   : $SQL.database.windows.net
database : $DB
login    : $ADMIN
password : $PASS
storage  : $ST
CRED
echo
echo "XONG. Thông tin kết nối lưu ở ~/bizmath_credentials.txt (đừng đưa lên git/chat)."
echo "Server: $SQL.database.windows.net | DB: $DB | Storage: $ST"
