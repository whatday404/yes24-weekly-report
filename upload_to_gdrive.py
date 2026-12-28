import os
import json
import glob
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

    csv_files = glob.glob("**/*.csv", recursive=True)
    target_files = [
        f for f in csv_files
        if "yes24_top100" in os.path.basename(f) or "yes24_team_sales" in os.path.basename(f)
    ]

    if not target_files:
        print("업로드할 yes24 CSV 파일을 찾지 못했습니다.")
        return

    for file_path in target_files:
        file_name = os.path.basename(file_path)
        query = f"name='{file_name}' and '{folder_id}' in parents and trashed=false"
        existing = service.files().list(
            q=query,
            fields="files(id, name)",
            supportsAllDrives=True,
            includeItemsFromAllDrives=True
        ).execute().get("files", [])

        media = MediaFileUpload(file_path, mimetype="text/csv", resumable=True)

        if existing:
            file_id = existing[0]["id"]
            service.files().update(
                fileId=file_id,
                media_body=media,
                supportsAllDrives=True
            ).execute()
            print(f"업데이트 완료: {file_name}")
        else:
            file_metadata = {"name": file_name, "parents": [folder_id]}
            service.files().create(
                body=file_metadata,
                media_body=media,
                fields="id",
                supportsAllDrives=True
            ).execute()
            print(f"신규 업로드 완료: {file_name}")

if __name__ == "__main__":
    main()
