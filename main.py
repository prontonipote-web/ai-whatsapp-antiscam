import os
import logging
import psycopg2
import base64
import stripe
import requests
import tempfile
from flask import Flask, request, jsonify
from openai import OpenAI

# --- CONFIGURAZIONE ---
app = Flask(__name__)

# Imposta il livello di log
logging.basicConfig(level=logging.INFO)

# Recupero variabili d'ambiente (Sicurezza per GitHub)
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")
WHATSAPP_TOKEN = os.environ.get("WHATSAPP_TOKEN")
WHATSAPP_PHONE_ID = os.environ.get("WHATSAPP_PHONE_ID")
VERIFY_TOKEN = os.environ.get("VERIFY_TOKEN", "prontonipote_segreto")
DATABASE_URL = os.environ.get("DATABASE_URL")
STRIPE_API_KEY = os.environ.get("STRIPE_API_KEY")
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET")

# Inizializzazione Client
client = OpenAI(api_key=OPENAI_API_KEY)
stripe.api_key = STRIPE_API_KEY

# --- PROMPT DI SISTEMA AVANZATO ---
BASE_SYSTEM_PROMPT = """
SEI PRONTONIPOTE.
Un assistente di sicurezza su WhatsApp per anziani.
Il tuo compito è ANALIZZARE IL CONTESTO del messaggio per rilevare truffe.

🧠 LOGICA DI ANALISI:
1. ANALISI LINK:
   - Link ufficiali (amazon.it, poste.it) -> ✅ SICURO.
   - Link strani (bit.ly, poste-info.xyz, link numerici) -> 🛑 TRUFFA.
2. RICHIESTE DI DATI/SOLDI:
   - Se chiedono PIN, Password o bonifici urgenti -> 🛑 TRUFFA.
3. TONO:
   - Sii gentile, rassicurante e breve.
   - Usa emoji: 🛑, ✅, 🛡️.
"""

@app.route("/", methods=["GET"])
def home():
    return "ProntoNipote AI Backend is Running.", 200

# --- WEBHOOK STRIPE (GESTIONE PAGAMENTI) ---
@app.route("/stripe_webhook", methods=["POST"])
def stripe_webhook():
    payload = request.get_data(as_text=True)
    sig_header = request.headers.get('Stripe-Signature')

    try:
        event = stripe.Webhook.construct_event(payload, sig_header, STRIPE_WEBHOOK_SECRET)
    except Exception as e:
        logging.error(f"Stripe Signature Error: {e}")
        return "Invalid signature", 400

    if event['type'] == 'checkout.session.completed':
        session = event['data']['object']
        
        # Recupero dati cliente
        nome_figlio = session.get('customer_details', {}).get('name', 'Tuo figlio')
        phone_parent = session.get('custom_fields', [{}])[0].get('text', {}).get('value')
        
        if not phone_parent:
            phone_parent = session.get('customer_details', {}).get('phone')

        if phone_parent:
            # Normalizzazione numero
            phone_parent = str(phone_parent).replace(" ", "").replace("-", "")
            if not phone_parent.startswith("+"): 
                phone_parent = "+39" + phone_parent if phone_parent.startswith("3") else "+" + phone_parent

            # Attivazione nel Database
            salva_utente_pagante(phone_parent, nome_figlio)
            
            # Messaggio di Benvenuto
            msg = f"Ciao! 👋 Sono ProntoNipote.\nL'abbonamento è attivo.\nInoltrami i messaggi sospetti: ti proteggo io! 🛡️"
            invia_whatsapp(phone_parent, msg)
            logging.info(f"NUOVO ABBONATO: {phone_parent}")

    return "Success", 200

# --- WEBHOOK WHATSAPP (VERIFICA) ---
@app.route("/webhook", methods=["GET"])
def verify_token():
    if request.args.get("hub.verify_token") == VERIFY_TOKEN:
        return request.args.get("hub.challenge")
    return "Forbidden", 403

# --- WEBHOOK WHATSAPP (CORE LOGIC) ---
@app.route("/webhook", methods=["POST"])
def webhook():
    try:
        data = request.json
        if data.get("object") == "whatsapp_business_account":
            for entry in data.get("entry", []):
                for change in entry.get("changes", []):
                    value = change.get("value", {})
                    if "messages" in value:
                        message = value["messages"][0]
                        mittente = message["from"]
                        
                        if not mittente.startswith("+"): mittente = "+" + mittente
                        
                        # Controllo Accesso (Trial / Pagante)
                        stato, nome_figlio = gestisci_accesso_utente(mittente)
                        
                        if stato == 'expired':
                            invia_whatsapp(mittente, "⛔ *PROVA TERMINATA*\nPer continuare a proteggerti, attiva l'abbonamento su: www.prontonipote.it")
                            return "OK", 200
                        
                        footer_promo = "\n\n💡 _Prova gratuita in corso._" if stato == 'trial' else ""
                        prompt = BASE_SYSTEM_PROMPT + f"\nL'utente è protetto da {nome_figlio}."

                        # Gestione Tipi Messaggio
                        if message["type"] == "text":
                            gestisci_testo(mittente, message["text"]["body"], prompt, footer_promo)
                        
                        elif message["type"] == "image":
                            invia_whatsapp(mittente, "📸 Analizzo l'immagine...") 
                            b64 = scarica_media_da_meta(message["image"]["id"], True)
                            if b64: 
                                risposta = chiedi_a_gpt_vision(b64, prompt)
                                invia_whatsapp(mittente, risposta + footer_promo)
                        
                        elif message["type"] == "audio":
                            invia_whatsapp(mittente, "👂 Ascolto il vocale...") 
                            path = scarica_media_da_meta(message["audio"]["id"], False)
                            if path:
                                txt = trascrivi_audio_whisper(path)
                                invia_whatsapp(mittente, f"📝 Hai detto: \"{txt}\"\nControllo...")
                                gestisci_testo(mittente, txt, prompt, footer_promo)
                                os.remove(path)

        return "OK", 200
    except Exception as e:
        logging.error(f"Webhook Error: {e}")
        return "Error", 500

# --- FUNZIONI DI SUPPORTO ---

def gestisci_testo(mittente, testo, prompt, footer=""):
    # Logica Ibrida: Prima cerca nel DB (Keyword Match), poi usa GPT
    risposta_db = cerca_truffa_nel_db(testo)
    
    if risposta_db:
        invia_whatsapp(mittente, risposta_db + footer)
    else:
        risposta_gpt = chiedi_a_gpt_text(testo, prompt)
        invia_whatsapp(mittente, risposta_gpt + footer)

def gestisci_accesso_utente(phone):
    """Gestisce il ciclo di vita dell'utente: Trial -> Expired -> Active"""
    try:
        conn = psycopg2.connect(DATABASE_URL)
        cur = conn.cursor()
        cur.execute("SELECT subscription_status, son_name, msg_count FROM users WHERE phone_number = %s", (phone,))
        res = cur.fetchone()
        
        if res:
            status, son_name, count = res
            if status == 'active':
                conn.close()
                return 'active', son_name
            
            # Limite messaggi gratuiti (es. 2)
            if (count or 0) < 2:
                cur.execute("UPDATE users SET msg_count = COALESCE(msg_count, 0) + 1 WHERE phone_number = %s", (phone,))
                conn.commit()
                conn.close()
                return 'trial', 'ProntoNipote'
            else:
                conn.close()
                return 'expired', 'ProntoNipote'
        else:
            # Nuovo Utente -> Creazione Trial
            cur.execute("INSERT INTO users (phone_number, son_name, subscription_status, msg_count) VALUES (%s, %s, 'trial', 1)", (phone, 'ProntoNipote'))
            conn.commit()
            conn.close()
            return 'trial', 'ProntoNipote'
    except Exception as e:
        logging.error(f"DB Access Error: {e}")
        return 'expired', 'Error' 

def cerca_truffa_nel_db(txt):
    """Cerca match nel database locale per risposte immediate"""
    try:
        conn = psycopg2.connect(DATABASE_URL)
        cur = conn.cursor()
        cur.execute("SELECT keywords, response FROM scams")
        rows = cur.fetchall()
        conn.close()
        
        txt_low = txt.lower()
        for keys, resp in rows:
            if sum(1 for w in keys if w in txt_low) >= 3: # Soglia di confidenza
                return resp
        return None
    except: return None

def salva_utente_pagante(phone, name):
    try:
        conn = psycopg2.connect(DATABASE_URL)
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO users (phone_number, son_name, subscription_status, msg_count) 
            VALUES (%s, %s, 'active', 0) 
            ON CONFLICT (phone_number) 
            DO UPDATE SET son_name = EXCLUDED.son_name, subscription_status = 'active', msg_count = 0;
        """, (phone, name))
        conn.commit()
        conn.close()
    except Exception as e:
        logging.error(f"DB Error: {e}")

# --- INTEGRAZIONI AI ---

def chiedi_a_gpt_text(txt, prompt):
    try:
        return client.chat.completions.create(
            model="gpt-4o-mini", 
            messages=[{"role":"system","content":prompt},{"role":"user","content":txt}], 
            max_tokens=200
        ).choices[0].message.content
    except: return "Ho un problema tecnico momentaneo. Riprova più tardi."

def chiedi_a_gpt_vision(b64, prompt):
    try:
        return client.chat.completions.create(
            model="gpt-4o-mini", 
            messages=[{
                "role":"user",
                "content":[
                    {"type":"text","text":prompt + "\nAnalizza questa immagine: è una truffa o una lettera/schermata legittima?"},
                    {"type":"image_url","image_url":{"url":f"data:image/jpeg;base64,{b64}"}}
                ]
            }], 
            max_tokens=300
        ).choices[0].message.content
    except: return "Non riesco a vedere bene l'immagine."

def trascrivi_audio_whisper(path):
    try:
        with open(path, "rb") as f: 
            return client.audio.transcriptions.create(model="whisper-1", file=f).text
    except: return ""

def scarica_media_da_meta(mid, img=True):
    try:
        headers = {"Authorization": f"Bearer {WHATSAPP_TOKEN}"}
        url = requests.get(f"https://graph.facebook.com/v18.0/{mid}", headers=headers).json().get("url")
        if not url: return None
        content = requests.get(url, headers=headers).content
        if img: return base64.b64encode(content).decode('utf-8')
        else:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".ogg") as f:
                f.write(content)
                return f.name
    except: return None

def invia_whatsapp(to, txt):
    requests.post(
        f"https://graph.facebook.com/v18.0/{WHATSAPP_PHONE_ID}/messages", 
        headers={"Authorization":f"Bearer {WHATSAPP_TOKEN}","Content-Type":"application/json"}, 
        json={"messaging_product":"whatsapp","to":to,"type":"text","text":{"body":txt}}
    )

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))