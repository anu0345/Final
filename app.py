from flask import Flask, render_template, request , redirect , session, jsonify
from pymongo import MongoClient
from transformers import pipeline
from werkzeug.utils import secure_filename
from difflib import SequenceMatcher
from gtts import gTTS
import tempfile
import os
from datetime import datetime
from collections import Counter
import wikipedia
import pyttsx3
import threading

app = Flask(__name__)
app.secret_key = "neuroassist_secret"

app.config['SESSION_PERMANENT'] = True
app.config['SESSION_TYPE'] = 'filesystem'


# MongoDB connection
client = MongoClient("mongodb://localhost:27017/")
db = client["neuroassist"]


patients = db["patients"]
collection_prompts = db["patient_prompts"]
collection_reminders = db["patient_reminders"]
collection_home = db["patient_home"]
collection_memory = db["patient_memory"]
collection_interactions = db["patient_interactions"]

# HuggingFace Model
generator = pipeline(
    "text2text-generation",
    model="google/flan-t5-small"
)

# Folder for memory uploads
UPLOAD_FOLDER = 'static/memories'
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

engine = pyttsx3.init()
# 🔥 select male voice
voices = engine.getProperty('voices')
engine.setProperty('voice', voices[0].id)  # usually male

engine.setProperty('rate', 160)  # speed
engine.setProperty('volume', 1.0)

def speak_thread(text):
    engine.say(text)
    engine.runAndWait()


# ===== Voice Function =====
def speak(text):
    t = threading.Thread(target=speak_thread, args=(text,))
    t.start()
    
def fetch_response_from_db(prompt, patient_name):
    
    ignore_words = {"who", "is", "what", "where", "the", "of", "a", "an"}

    prompt_words = set(prompt.lower().split()) - ignore_words

    prompts = collection_prompts.find({"patient_name": patient_name})

    best_match = None
    max_score = 0

    for p in prompts:

        db_words = set(p["prompt"].lower().split()) - ignore_words

        score = len(prompt_words & db_words)

        if score > max_score:
            max_score = score
            best_match = p["response"]

    # 🔥 threshold
    if max_score >= 1:
        return best_match

    return None

def detect_intent(prompt):

    prompt = prompt.lower()

    if any(w in prompt for w in ["take me", "go to", "navigate"]):
        return "navigation"

    elif any(w in prompt for w in ["play", "song", "music"]):
        return "music"

    elif any(w in prompt for w in ["medicine", "tablet"]):
        return "medicine"

    elif any(w in prompt for w in ["who is", "what is", "where is"]):
        return "general"

    return "unknown"

def get_ai_response(prompt):

    ai = generator(
        f"Answer clearly in one sentence: {prompt}",
        max_length=60,
        do_sample=True,
        temperature=0.6
    )

    response = ai[0]["generated_text"]

    # remove repeated prompt
    response = response.replace(prompt, "").strip()

    return response

def get_live_answer(prompt):

    try:
        result = wikipedia.summary(prompt, sentences=1)
        return result

    except wikipedia.exceptions.DisambiguationError:
        return "I found multiple results. Please be more specific."

    except wikipedia.exceptions.PageError:
        return None

    except Exception:
        return None

  
# Home Page
@app.route('/')
def index():
    if "patient_name" not in session:
        return redirect('/caregiver')
    
    return render_template('index.html',patient_name=session.get("patient_name"))


# Caregiver Login
@app.route('/caregiver')
def caregiver():
    
    return render_template("caregiver_login.html")

@app.route('/caregiver_login', methods=['POST'])
def caregiver_login():
    session.clear()   # 🔥 VERY IMPORTANT
    
    session.permanent = True   # 👈 ADD THIS 🔥

    patient_name = request.form['patient_name']
    caregiver_name = request.form['caregiver_name']

    # store in MongoDB
    patients.insert_one({
        "patient_name": patient_name,
        "caregiver_name": caregiver_name
    })

    # store in session
    session["patient_name"] = patient_name
    session["caregiver_name"] = caregiver_name
    

    return redirect('/')   # 👈 index ku pogum

@app.route('/logout')
def logout():
    session.clear()   # 🔥 old session remove
    return redirect('/caregiver')   # 🔥 back to login page

# Caregiver Dashboard
@app.route('/caregiver_dashboard')
def caregiver_dashboard():
    if "patient_name" not in session:
        return redirect('/caregiver') 
    
    patient_name = session.get("patient_name")
    caregiver_name = session.get("caregiver_name")  
    
     # 🔥 Patient Details
    patient = patients.find_one({"patient_name": patient_name})

    # 🔥 Interactions (voice history)
    interactions = list(
        collection_interactions.find(
            {"patient_name": patient_name}
        ).sort("_id", -1)
    )
    # ✅ Daily usage count
    dates = [
        i["timestamp"].split(" ")[0]
        for i in interactions if "timestamp" in i
    ]

    daily_usage = dict(Counter(dates))

    # ✅ Last active time
    last_active = interactions[0]["timestamp"] if interactions else "No activity"


    return render_template("caregiver_dashboard.html",patient_name=session.get("patient_name"),caregiver_name=session.get("caregiver_name") 
                           , patient = patient , prompts = interactions,total_prompts=len(interactions)
                           , daily_usage=daily_usage,
                            last_active=last_active) #

@app.route('/restore_session', methods=['POST'])
def restore_session():

    data = request.get_json()
    patient_name = data.get("patient_name")
    caregiver_name = data.get("caregiver_name") #

    if patient_name:
        session["patient_name"] = patient_name
        session["caregiver_name"] = caregiver_name #
        session["active"] = True

    return jsonify({"status": "restored"})


# Add Prompt Page
@app.route('/add_prompt', methods=['GET', 'POST'])
def add_prompt():
    if "patient_name" not in session:
        return redirect('/caregiver')
    

    if request.method == "POST":

        patient_name = session["patient_name"]

        prompt = request.form['prompt']
        response = request.form['response']

        collection_prompts.insert_one({
            "patient_name": patient_name,
            "prompt": prompt,
            "response": response
        })

        return redirect('/')   # ✅ FIXED 🔥

    return render_template("add_prompt.html")



# Reminder Page
@app.route('/add_reminder',methods=['GET','POST'])
def add_reminder():
    if request.method == "POST":

        patient_name = session["patient_name"]

        reminder = request.form['reminder']
        time = request.form['time']
        date = request.form['date']
        type = request.form["type"]

        collection_reminders.insert_one({
            "patient_name": patient_name,
            "reminder": reminder,
            "date": date,
            "time": time,
            "type":type
        })
        return render_template(
            "add_reminder.html",
            success="Reminder added successfully!"
        )

    return render_template("add_reminder.html")



# Add Home Location Page
@app.route('/add_home',methods = ['GET','POST'])
def add_home():
    
    if "patient_name" not in session:
        return redirect('/caregiver')
    
    if request.method == "POST":
        
        patient_name = session["patient_name"]

        lat = request.form.get('lat')
        lng = request.form.get('lng')

        collection_home.insert_one({
        "patient_name": patient_name,
        "latitude": lat,
        "longitude": lng
    })

        return render_template(
        "add_home.html",
        success="Home location saved successfully!"
    )
    return render_template("add_home.html")



# Memory Upload Page
@app.route('/memory_upload', methods=['GET','POST'])
def memory_upload():
    if request.method == "POST":

        patient_name = session["patient_name"]

        description = request.form['description']
        image = request.files['image']

        filename = secure_filename(image.filename)
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)

        image.save(filepath)

        collection_memory.insert_one({
            "patient_name": patient_name,
            "description": description,
            "image_path": filepath
        })

        return render_template(
            "memory_upload.html",
            success="Memory uploaded successfully!"
        )

    return render_template("memory_upload.html")



# Voice Assistant Page
@app.route('/voice_assistant')
def voice_assistant():
    
    if "patient_name" not in session:
        return redirect('/caregiver')
    return render_template('voice_assistant.html')

# ===== Voice Processing =====
@app.route("/voice_query", methods=["POST"])
def voice_query():

    if "patient_name" not in session:
        return jsonify({"error": "Session expired"})

    patient_name = session["patient_name"]

    data = request.json
    prompt = data["text"].lower().strip()

    # 🧠 Step 1: Intent detection
    intent = detect_intent(prompt)

    # 🚨 Navigation
    if intent == "navigation" and "home" in prompt:
        speak("Taking you home")
        return jsonify({
            "action": "navigate_home",
            "response": "Taking you home"
        })

    # 🎵 Music
    if intent == "music":
        return jsonify({
            "action": "play_music",
            "response": "Playing music"
        })

    # 💊 Medicine
    if intent == "medicine":
        response = "Please take your medicine on time"
        speak(response)
        return jsonify({"response": response})

    # 🧠 Step 2: DB match
    response = fetch_response_from_db(prompt, patient_name)
    
    # 🌐 Step 3: LIVE Wikipedia
    if not response:
        response = get_live_answer(prompt)

    # 🤖 Step 3: AI fallback
    if not response:
        response = get_ai_response(prompt)

    # 🔊 Speak
    speak(response)

    # 📝 Save history
    collection_interactions.insert_one({
        "patient_name": patient_name,
        "prompt": prompt,
        "response": response,
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    })

    return jsonify({"response": response})

# Map Navigation Page
@app.route('/navigation')
def navigation():
    if "patient_name" not in session:
        return redirect('/caregiver')

    patient_name = session["patient_name"]

    # 🔥 fetch latest location
    home = collection_home.find_one(
        {"patient_name": patient_name},
        sort=[("_id", -1)]
    )

    if not home:
        return "❌ No home location found. Add home first!"

    lat = home.get("latitude")
    lon = home.get("longitude")

    if not lat or not lon:
        return "❌ Invalid location data!"

    try:
        home_lat = float(lat)
        home_lon = float(lon)
    except:
        return "❌ Conversion error!"

    return render_template(
        "map_navigation.html",
        home_lat=home_lat,
        home_lon=home_lon
    )
    




# Memory Album Page
@app.route('/memory_album')
def memory_album():
    
    patient_name = session["patient_name"]

    memories = list(
        collection_memory.find(
            {"patient_name": patient_name}
        )
    )
    
    return render_template('memory_album.html', memories=memories)

@app.route('/get_reminders')
def get_reminders():

    patient_name = session.get("patient_name")

    reminders = list(collection_reminders.find(
        {"patient_name": patient_name},   # 🔥 only that patient data
        {"_id": 0}
    ))

    return jsonify(reminders)

@app.route("/emergency", methods=["POST"])
def emergency():

    data = request.json

    alert = {
        "patient_name": data.get("patient"),
        "message": data.get("message"),
        "caregiver_name": "John",   # later dynamic ah change pannalam
        "status": "active",
        "acknowledged": False,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }

    db.alerts.insert_one(alert)

    return jsonify({
        "status": "success",
        "message": "Emergency stored"
    })
    
@app.route("/get_alerts", methods=["GET"])
def get_alerts():

    alerts = list(db.alerts.find(
        {"status": "active"},
        {"_id": 0}
    ))

    return jsonify(alerts)


def load_json_data():

    import os, json

    folder = "data"

    if not os.path.exists(folder):
        print("❌ data folder not found")
        return

    for file in os.listdir(folder):

        if file.endswith(".json"):

            path = os.path.join(folder, file)

            try:
                with open(path) as f:
                    data = json.load(f)

                # 🔥 if dict → convert to list
                if isinstance(data, dict):
                    data = list(data.values())[0]

                # 🔥 insert based on filename
                if "patients" in file:
                    patients.insert_many(data)

                elif "prompts" in file:
                    collection_prompts.insert_many(data)

                elif "reminders" in file:
                    collection_reminders.insert_many(data)

                elif "home" in file:
                    collection_home.insert_many(data)

                print(f"✅ Loaded {file}")

            except Exception as e:
                print(f"❌ Error in {file}:", e)

    print("🔥 All JSON data loaded successfully!")




# Run Server
if __name__ == '__main__':
    #load_json_data()
    app.run(host="0.0.0.0", port=5000,debug=True)