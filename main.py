from fastapi import FastAPI, Request, UploadFile, File
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from crewai import Task, Crew
from sqlmodel import Session, select
from datetime import date, timedelta
import os

from database import engine
from models import Medicine, Patient
from agents import concierge_agent, safety_agent, compliance_agent, proactive_agent, environmental_agent
from integrations import init_integrations
from vision import verify_prescription_with_gemini

# Initialize LangSmith Traceability
init_integrations()

app = FastAPI(title="Nexus AI Pharmacy Core")

# CORS allows your simple HTML file to talk to this backend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- 1. FRONTEND ROUTE ---
@app.get("/")
async def serve_ui():
    """Serves your index.html file."""
    return FileResponse("index.html")

# --- 2. VISION AI ROUTE ---
@app.post("/upload")
async def upload_rx(file: UploadFile = File(...)):
    """Reads prescription images using Gemini 2.5."""
    contents = await file.read()
    extracted_data = verify_prescription_with_gemini(contents)
    return {"status": "success", "extracted_text": extracted_data}

# --- 3. COPILOT MULTI-AGENT ROUTE ---
@app.post("/chat")
async def process_order(request: Request):
    """Handles patient chat and triggers the Agentic Safety pipeline."""
    data = await request.json()
    user_query = data.get("text")
    user_email = data.get("email", "aryanbhandari621@gmail.com")

    task1 = Task(
        description=f"Extract the requested medicine and quantity from this text: '{user_query}'",
        expected_output="The name of the medicine and quantity requested.",
        agent=concierge_agent
    )
    
    task2 = Task(
        description=f"Retrieve the medical history for the patient with email: {user_email}. Evaluate their record against the requested medicine to see if it is safe.",
        expected_output="A definitive safety approval or rejection based on the database facts.",
        agent=safety_agent
    )
    
    task3 = Task(
        description=(
            "Review the safety decision from Task 2. If approved, use the check_inventory_and_policy tool. "
            "If safe and in stock, use the trigger_fulfillment_webhook tool. "
            "CRITICAL INSTRUCTION: You MUST output your final answer using EXACTLY this template:\n\n"
            "<details style='background:#f1f5f9; padding:8px; border-radius:5px; margin-bottom:10px; font-size:12px; color:#475569;'>\n"
            "<summary style='cursor:pointer; font-weight:bold;'>🔍 View Agent Reasoning</summary>\n"
            "Briefly summarize the safety and inventory facts here in plain text.\n"
            "</details>\n\n"
            "[Insert your friendly, professional customer-facing message here confirming or rejecting the order.]\n\n"
            "ABSOLUTE RULE: NEVER output raw JSON, dictionaries (like {'medicine_name': ...}), or internal tool commands in your final text."
        ),
        expected_output="An HTML accordion and a friendly text message. No JSON or tool syntax allowed.",
        agent=compliance_agent
    )

    crew = Crew(agents=[concierge_agent, safety_agent, compliance_agent], tasks=[task1, task2, task3], verbose=True)
    result = crew.kickoff()
    
    return {"response": str(result)}

# --- 4. ADMIN DASHBOARD & KPI ROUTE ---
@app.get("/api/admin")
async def get_admin_data():
    """Aggregates dashboard stats, live inventory, and 7-day runout alerts."""
    with Session(engine) as session:
        meds = session.exec(select(Medicine)).all()
        patients = session.exec(select(Patient)).all()
        
        # Calculate KPIs
        low_stock_count = len([m for m in meds if m.stock_quantity < 15])
        out_of_stock_count = len([m for m in meds if m.stock_quantity == 0])
        
        # Calculate 7-Day Runout Window
        today = date.today()
        seven_days_from_now = today + timedelta(days=7)
        
        refills = []
        for p in patients:
            if p.refill_due_date and today <= p.refill_due_date <= seven_days_from_now:
                refills.append(p)
                
        return {
            "stats": {"total_medicines": len(meds), "low_stock": low_stock_count, "out_of_stock": out_of_stock_count},
            "inventory": meds,
            "refills": refills
        }

# --- 5. PREDICTIVE FORECAST ROUTE ---
@app.get("/api/predict")
async def run_prediction():
    """Triggers the Proactive Agent to analyze historical data."""
    predict_task = Task(
        description=(
            "Execute the analyze_historical_demand tool to scan the database. "
            "Write a professional 'Predictive Inventory & Patient Care Report'. "
            "Section 1: The highest-selling trending medicines that need increased buffer stock. "
            "Section 2: What bulk orders need to be placed with suppliers right now based on stock depletion. "
            "Section 3: Specific patients who are finishing their courses and need proactive outreach. "
            "Format with clear HTML bullet points and bold text."
        ),
        expected_output="A structured predictive HTML report based on historical database records.",
        agent=proactive_agent 
    )
    crew = Crew(agents=[proactive_agent], tasks=[predict_task], verbose=True)
    report = crew.kickoff()
    return {"report": str(report)}

# --- 6. 7-DAY AUTOMATED REMINDER ROUTE ---
@app.post("/api/send_weekly_reminders")
async def send_weekly_reminders():
    """Finds all patients running out in the next 7 days and triggers communication."""
    with Session(engine) as session:
        today = date.today()
        seven_days_from_now = today + timedelta(days=7)
        
        patients_to_warn = session.exec(
            select(Patient)
            .where(Patient.refill_due_date >= today)
            .where(Patient.refill_due_date <= seven_days_from_now)
        ).all()
        
        notified_count = 0
        print("\n--- INITIATING AI OUTREACH PROTOCOL ---")
        for p in patients_to_warn:
            print(f"📧 [SENT TO {p.patient_email}]: {p.patient_name}, your {p.needs_refill_for} runs out on {p.refill_due_date}. Reply to your Copilot to refill.")
            notified_count += 1
        print("----------------------------------------\n")
            
        return {"status": "success", "message": f"Successfully blasted {notified_count} AI reminders to patients running out this week."}

# --- 7. NEW: LIVE ENVIRONMENTAL & OUTBREAK ROUTE ---
@app.get("/api/environmental_alerts")
async def run_environmental_scan():
    """Triggers the Environmental Agent to check live weather and news."""
    env_task = Task(
        description=(
            "Execute the fetch_live_environmental_threats tool. "
            "Write an 'Emergency Environmental & Outbreak Alert Report'. "
            "Section 1: The current live weather and AQI analysis. "
            "Section 2: Active local health threats and virus outbreaks. "
            "Section 3: EXACT emergency medicines the pharmacy needs to order right now to prepare the community for these specific live threats (e.g., Asthma inhalers for bad AQI, eye drops for Conjunctivitis). "
            "Format with clear HTML bullet points and bold text."
        ),
        expected_output="An HTML report predicting medical demand based on live weather and news.",
        agent=environmental_agent
    )
    crew = Crew(agents=[environmental_agent], tasks=[env_task], verbose=True)
    report = crew.kickoff()
    return {"report": str(report)}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)