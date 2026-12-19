# AirCorr Watch
### AI Maintenance Window Planner for Punjab Industry

Built for the **Pak Angels Cohort 12 Hackathon**.

AirCorr Watch helps plant maintenance managers in **Lahore, Faisalabad, Sialkot, Gujranwala, and Multan** answer one practical question:

> Can we coat, weld, or inspect outdoor steel this week — and which assets need inspection first?

The application combines city-level weather and air-quality data, rule-based maintenance screening, asset exposure prioritization, and bilingual AI-generated briefings to support industrial maintenance planning.

---

## 1. Problem Statement

Outdoor steel assets in industrial areas are exposed to humidity, seasonal fog, smog, and air pollution. These environmental conditions can increase corrosion risks.

Performing coating work during damp conditions or welding during unsuitable weather can contribute to poor coating adhesion, premature deterioration, rework, and unplanned maintenance downtime.

AirCorr Watch provides a data-driven planning interface to help maintenance teams evaluate environmental conditions before scheduling outdoor maintenance activities.

## 2. What It Does

- Retrieves city-level weather and air-quality data.
- Uses previously cached SQLite data when live API data is unavailable. Sample data is also provided for backend testing.
- Displays a stale-data warning when fallback or incomplete data is used.
- Evaluates suitable windows for outdoor steel coating and welding.
- Screens environmental corrosion indicators.
- Prioritizes registered assets for inspection.
- Generates concise **English and Urdu (RTL)** maintenance briefings in structured JSON using Google Gemini.
- Provides a manager **Approve** action to maintain human oversight.
- Stores application records and cached data using SQLite.

## 3. Supported Cities

AirCorr Watch currently supports five Punjab industrial cities:

- Lahore
- Faisalabad
- Sialkot
- Gujranwala
- Multan

The analysis uses city-level environmental data. Actual conditions within individual industrial facilities may differ.

## 4. How It Works

### Step 1: Select a City

The user selects one of the five supported industrial cities from the dashboard.

### Step 2: Retrieve Environmental Data

The Python backend retrieves weather and air-quality information through the Open-Meteo API.

When live data is unavailable, the application attempts to use the latest cached SQLite snapshot and displays a warning about data freshness. Sample data is available separately for backend testing.

### Step 3: Evaluate Maintenance Windows

The rule-based risk engine evaluates environmental conditions against configured screening thresholds.

It identifies potentially suitable periods for:

- Outdoor steel coating
- Welding activities

It also provides inspection prioritization based on registered asset exposure.

These results are preliminary screening estimates, not certified engineering assessments.

### Step 4: Prioritize Assets

The application maintains asset records such as:

- Structural steel
- Switchgear enclosures
- Solar frames
- Galvanized steel structures

Asset exposure indicators help identify which registered assets should receive inspection attention first.

### Step 5: Generate an AI Briefing

Google Gemini generates a concise English and Urdu maintenance briefing using the supplied analysis.

The AI layer summarizes the available results. It does not independently calculate corrosion risk or make engineering decisions.

### Step 6: Manager Review and Approval

A maintenance manager reviews the generated briefing and can use the **Approve** action to confirm the proposed maintenance plan.

Human review remains necessary before any physical maintenance activity.

## 5. Technology Stack (Free Tools)

| Component | Technology | Purpose |
|---|---|---|
| Backend & Logic | Python | Data processing and maintenance screening |
| Dashboard & Frontend | Streamlit | Interactive application interface |
| Data Visualization | Plotly | Weather and environmental charts |
| Hosting | Streamlit Community Cloud | Application deployment |
| Version Control | GitHub | Source code management |
| AI Summary Layer | Google Gemini API | Bilingual briefing generation |
| Data Sources | Open-Meteo API | Weather and air-quality information |
| Local Storage | SQLite | Caching and application records |

## 6. Project Structure

```text
AirCorr-Watch/
│
├── app.py
├── config.py
├── data_fetch.py
├── risk_engine.py
├── asset_store.py
├── briefing.py
├── run_check.py
├── save_sample.py
├── test_engine.py
├── sample_data.json
├── requirements.txt
├── README.md
└── .gitignore
```

The `.streamlit/secrets.toml` file is a local configuration file and should not be committed to GitHub.

## 7. Installation and Local Setup

### Prerequisites

- Python 3.13 (used for local development and testing).
- Git
- Internet connection for live environmental data and Gemini API access.

### Step 1: Clone the Repository

```bash
git clone https://github.com/Shehbaz-Hussain/AirCorr-Watch.git
cd AirCorr-Watch
```

### Step 2: Create a Virtual Environment

```bash
python -m venv .venv
```

### Step 3: Activate the Environment

**Windows PowerShell:**

```powershell
.\.venv\Scripts\Activate.ps1
```

**Linux/macOS:**

```bash
source .venv/bin/activate
```

### Step 4: Install Dependencies

```bash
pip install -r requirements.txt
```

### Step 5: Run the Application

```bash
streamlit run app.py
```

Streamlit will provide a local URL, usually:

```text
http://localhost:8501
```

Open this address in your browser.

## 8. Gemini API Configuration

Gemini is used for bilingual maintenance briefing generation.

To enable the AI briefing feature, configure your API key locally.

Create:

```text
.streamlit/secrets.toml
```

Add:

```toml
GEMINI_API_KEY = "YOUR_GEMINI_API_KEY"
GEMINI_MODEL = "gemini-3.8-flash"
```

Replace the placeholder with your own API key.

**Security:** Never upload API keys, passwords, or private credentials to GitHub.

If the Gemini API key is not configured or the API request fails, the application can use its fallback briefing mechanism.

## 9. Streamlit Community Cloud Deployment

The application can be deployed using Streamlit Community Cloud.

General deployment steps:

1. Sign in to Streamlit Community Cloud.
2. Connect your GitHub account.
3. Select the AirCorr Watch repository.
4. Select the `main` branch.
5. Set the application entry point to `app.py`.
6. Configure the required Gemini secrets in the Streamlit application settings.
7. Deploy the application.
8. Open the generated application URL and test the dashboard.

The GitHub repository must be accessible to the account used for deployment.

**Storage note:** SQLite files on Streamlit Community Cloud should not be treated as guaranteed persistent storage. Application data may not survive a restart or redeployment. This deployment is intended for the hackathon demonstration, not as a production database solution.

## 10. Testing

The project includes backend engine tests.

Run:

```bash
python test_engine.py
```

Run the backend screening check:

```bash
python run_check.py
```

These commands help verify the rule-based engine and backend data workflow independently of the dashboard.

## 11. Honest Limitations and Scope Boundaries

### Not an Engineering Standard

AirCorr Watch provides planning guidance based on general environmental indicators. It does not certify compliance with ISO, ASTM, or other industrial coating and welding standards.

### City-Level Data Only

Weather and air-quality readings represent city-level conditions, not the exact microclimate inside a factory yard.

### Surface Preparation Is Not Measured

The application does not measure actual steel surface temperature, moisture film, rust grade, chloride concentration, or coating thickness.

On-site physical inspection remains mandatory.

### Data Freshness

Free API services may experience rate limits, delays, or outages. When available, cached data may be displayed with a stale-data warning. Offline sample data is provided separately for backend testing.

### AI Briefing Limitations

Gemini summarizes the supplied analysis. It does not replace the rule-based screening engine, professional engineering judgment, or physical inspection.

### Human Decision Required

Maintenance recommendations must be reviewed by a qualified maintenance manager before work begins.

## 12. Team Members and Responsibilities

| Member | Primary Responsibilities |
|---|---|
| Muhammad Waleed | Lead, Backend & Final Submission |
| Shehbaz Hussain | App, GitHub & Streamlit Deployment |
| Muhammad Faisal | Gemini Prompts, Slides & 90s Script |
| Kainat | PRD & README |
| Rukhma | QA Testing |
| Uzair | Progress Tracking & Coordination |

All team members receive equal credit.

---

**AirCorr Watch** | Pak Angels Cohort 12 Hackathon
