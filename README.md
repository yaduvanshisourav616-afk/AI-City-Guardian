# AI City Guardian — MVP

A student prototype for road-damage reporting and repair verification.

## Included
- `app.py`: Streamlit application
- `requirements.txt`: minimal Python dependencies
- `tests/test_logic.py`: lightweight automated tests for core helper logic
- `data/`: SQLite database is created here at first run
- `uploads/`: uploaded images are stored here at first run

## Requirements
- Python 3.10 or newer
- Internet is not required to run the local app after packages are installed, except where optional map tiles or hosting services require it.

## Run on Windows
1. Extract the ZIP.
2. Open Command Prompt or PowerShell in the extracted `ai_city_guardian` folder.
3. Create and activate a virtual environment:

   ```powershell
   py -m venv .venv
   .venv\Scripts\activate
   ```

4. Install dependencies:

   ```powershell
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   ```

5. Start the app:

   ```powershell
   streamlit run app.py
   ```

6. The browser should open automatically. If not, use the local URL printed in the terminal, usually `http://localhost:8501`.

## First use
- Open the sidebar and choose **Load sample reports** to create clearly synthetic demo records.
- Go to **Submit a report** to add a real test report with a photo.
- Go to **Manage & verify** to change a status and record verification evidence.
- Go to **Dashboard** for summary metrics and a map.
- Go to **Report history** to filter and export CSV.

## Important limitations
- This MVP does **not yet run an AI road-damage model**. It stores reports and requires human review. This is intentional: never show made-up AI predictions.
- Sample map coordinates are illustrative and do not indicate real road defects.
- Due dates are demonstration defaults, not official commitments.
- There is no production authentication or role-based access control. Do not deploy publicly with real personal or sensitive data until authentication, storage security, backups, privacy notices and access control have been added.
- It is not a certified engineering or road-safety assessment tool.

## Suggested next development stages
1. Add a real pretrained road-damage model with documented license and evaluation.
2. Add authentication and role-based access control.
3. Add image hashing / stronger geospatial duplicate detection.
4. Add a proper map component and cluster markers.
5. Add backups, privacy controls and deployment configuration.
6. Test on a separately labeled local dataset before claiming accuracy.

## Manual acceptance tests
See **About & tests** inside the app for the checklist. Also test a restart to verify that SQLite records persist.
