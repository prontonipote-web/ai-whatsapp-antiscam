# 🛡️ ProntoNipote - AI Anti-Scam Bot for WhatsApp

Un assistente intelligente basato su WhatsApp che protegge gli anziani dalle truffe online analizzando messaggi di testo, immagini e audio in tempo reale.

## 🚀 Funzionalità Principali
- **Analisi Testuale Avanzata:** Rileva tentativi di phishing, smishing e ingegneria sociale usando GPT-4o.
- **Visione Artificiale:** L'utente può inviare screenshot o foto di lettere cartacee; l'AI le legge e verifica la legittimità.
- **Analisi Vocale:** Trascrive e analizza note vocali sospette (es. truffa del "finto nipote") usando OpenAI Whisper.
- **Gestione Abbonamenti:** Integrazione completa con Stripe (Trial Gratuito, Pagamento Annuale).
- **Limitazione Accesso:** Database utenti per gestire prove gratuite e bloccare i non paganti.

## 🛠️ Tech Stack
- **Backend:** Python, Flask
- **AI:** OpenAI API (GPT-4o, Whisper-1, Vision)
- **Messaging:** WhatsApp Cloud API (Meta for Developers)
- **Database:** PostgreSQL (Hosted on Supabase)
- **Payments:** Stripe Webhooks
- **Deployment:** Railway / Render

## 📦 Installazione e Setup
1. Clona la repository:
   ```bash
   git clone https://github.com/TUO_USERNAME/ai-whatsapp-antiscam.git


2. Bash - pip install -r requirements.txt

3. Configura le variabili d'ambiente nel file .env:
OPENAI_API_KEY
WHATSAPP_TOKEN
STRIPE_API_KEY
DATABASE_URL

4. Bash - python main.py

Progetto sviluppato da Michele Vallenari

