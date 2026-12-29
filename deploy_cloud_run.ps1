# Script triển khai 1 lệnh lên Google Cloud Run (Web + Mobile PWA + API + LIVE GEE)
# Yêu cầu: đã cài Google Cloud CLI (`gcloud auth login`)

param(
    [string]$ProjectId = "warning-519209",
    [string]$Region = "asia-southeast1",
    [string]$ServiceName = "dalat-wildfire-warning",
    [string]$ServiceAccountEmail = "wildfire-bot@warning-519209.iam.gserviceaccount.com"
)

$ErrorActionPreference = "Stop"
Write-Host "=== Triển khai $ServiceName lên Google Cloud Run ($ProjectId / $Region) ===" -ForegroundColor Cyan

gcloud config set project $ProjectId
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com earthengine.googleapis.com

# Cấp quyền Earth Engine cho Service Account (nếu chưa có)
gcloud projects add-iam-policy-binding $ProjectId `
    --member="serviceAccount:$ServiceAccountEmail" `
    --role="roles/earthengine.writer" | Out-Null

# Đọc khóa Service Account JSON để đưa vào biến môi trường bảo mật
$saKeyPath = Join-Path $PSScriptRoot "service-account-key.json"
if (-not (Test-Path $saKeyPath)) {
    throw "Không tìm thấy $saKeyPath. Hãy đặt khóa JSON Service Account tại thư mục gốc dự án."
}

gcloud run deploy $ServiceName `
    --source . `
    --region $Region `
    --allow-unauthenticated `
    --memory 1Gi `
    --cpu 1 `
    --timeout 120 `
    --service-account $ServiceAccountEmail `
    --set-env-vars "WILDFIRE_DATA_MODE=gee,GEE_PROJECT_ID=$ProjectId,FORECAST_CACHE_TTL_MINUTES=180"

Write-Host "=== Triển khai hoàn tất! Mở đường link Service URL trên máy tính hoặc điện thoại để cài App (PWA). ===" -ForegroundColor Green
