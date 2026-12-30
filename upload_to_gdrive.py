import os
import json
from pathlib import Path
from report_data import date_tag
from yes24_auto_collector import find_or_create_data_folder, upload_csv_to_drive
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

def main():
    creds_json = os.environ.get("GDRIVE_SERVICE_ACCOUNT_JSON")
    folder_id = os.environ.get("GDRIVE_FOLDER_ID")

    if not creds_json or not folder_id:
        raise ValueError("GDRIVE_SERVICE_ACCOUNT_JSON 또는 GDRIVE_FOLDER_ID 시크릿이 비어 있습니다.")

    creds_info = json.loads(creds_json)
    creds = service_account.Credentials.from_service_account_info(
        creds_info, scopes=["https://www.googleapis.com/auth/drive"]
    )
    service = build("drive", "v3", credentials=creds)

    tag = date_tag()
    target_files = [f"yes24_top100_{tag}.csv", f"yes24_team_sales_{tag}.csv"]
    if any(not Path(f).is_file() for f in target_files):
        raise RuntimeError("오늘 수집된 정상 CSV가 없습니다. 과거 파일을 다시 올리지 않습니다.")
    # Preserve the existing root paths and the team cache's data/ path.
    # Only today's snapshots are transferred; no historical re-upload.
    for file_path in target_files:
        upload_csv_to_drive(service, file_path, folder_id, Path(file_path).name)
    data_folder_id = find_or_create_data_folder(service, folder_id)
    team_file = target_files[1]
    upload_csv_to_drive(service, team_file, data_folder_id, team_file)

if __name__ == "__main__":
    main()
