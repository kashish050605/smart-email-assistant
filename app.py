import os
import json
import base64
from flask import Flask, request, jsonify, redirect, url_for, session, render_template_string
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
import datetime

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'your-secret-key-here')  # Change this!

# Gmail API configuration
SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']
CLIENT_SECRETS_FILE = 'credentials.json'  # You'll need to create this

# Store user credentials (in production, use a proper database)
user_credentials = {}

@app.route("/")
def home():
    return """
    <h1>🚀 Smart Email Assistant</h1>
    <p>Automatically analyze your Gmail emails!</p>
    <a href="/auth">Connect Gmail Account</a> | 
    <a href="/emails">View Recent Emails</a> | 
    <a href="/manual">Manual Analysis</a>
    """

@app.route("/auth")
def authorize():
    """Start the OAuth2 authorization flow"""
    try:
        flow = Flow.from_client_secrets_file(
            CLIENT_SECRETS_FILE, 
            scopes=SCOPES,
            redirect_uri=url_for('oauth_callback', _external=True)
        )
        
        authorization_url, state = flow.authorization_url(
            access_type='offline',
            include_granted_scopes='true'
        )
        
        session['state'] = state
        return redirect(authorization_url)
    
    except Exception as e:
        return f"Error: {str(e)}. Make sure you have credentials.json file!"

@app.route("/oauth/callback")
def oauth_callback():
    """Handle OAuth2 callback"""
    try:
        state = session['state']
        
        flow = Flow.from_client_secrets_file(
            CLIENT_SECRETS_FILE,
            scopes=SCOPES,
            state=state,
            redirect_uri=url_for('oauth_callback', _external=True)
        )
        
        flow.fetch_token(authorization_response=request.url)
        
        credentials = flow.credentials
        session['credentials'] = credentials_to_dict(credentials)
        
        return redirect(url_for('list_emails'))
    
    except Exception as e:
        return f"OAuth error: {str(e)}"

@app.route("/emails")
def list_emails():
    """Fetch and display recent emails"""
    if 'credentials' not in session:
        return redirect(url_for('authorize'))
    
    try:
        credentials = Credentials(**session['credentials'])
        service = build('gmail', 'v1', credentials=credentials)
        
        # Get recent emails (last 10)
        results = service.users().messages().list(
            userId='me', 
            maxResults=10,
            q='in:inbox'  # Only inbox emails
        ).execute()
        
        messages = results.get('messages', [])
        
        emails_data = []
        for message in messages:
            email_data = get_email_details(service, message['id'])
            if email_data:
                # Analyze each email
                analysis = analyze_email_content(email_data['subject'], email_data['body'])
                email_data['analysis'] = analysis
                emails_data.append(email_data)
        
        return render_template_string(EMAIL_LIST_TEMPLATE, emails=emails_data)
    
    except Exception as e:
        return f"Error fetching emails: {str(e)}"

@app.route("/analyze-gmail", methods=["POST"])
def analyze_gmail_email():
    """Analyze a specific Gmail email by ID"""
    if 'credentials' not in session:
        return jsonify({"error": "Not authenticated"}), 401
    
    try:
        data = request.json
        message_id = data.get('message_id')
        
        credentials = Credentials(**session['credentials'])
        service = build('gmail', 'v1', credentials=credentials)
        
        email_data = get_email_details(service, message_id)
        if not email_data:
            return jsonify({"error": "Email not found"}), 404
        
        analysis = analyze_email_content(email_data['subject'], email_data['body'])
        
        return jsonify({
            "email": email_data,
            "analysis": analysis
        })
    
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/sync-emails")
def sync_emails():
    """Sync and analyze recent emails"""
    if 'credentials' not in session:
        return jsonify({"error": "Not authenticated"}), 401
    
    try:
        credentials = Credentials(**session['credentials'])
        service = build('gmail', 'v1', credentials=credentials)
        
        # Get emails from last 24 hours
        yesterday = datetime.datetime.now() - datetime.timedelta(days=1)
        query = f'after:{yesterday.strftime("%Y/%m/%d")}'
        
        results = service.users().messages().list(
            userId='me',
            q=query,
            maxResults=50
        ).execute()
        
        messages = results.get('messages', [])
        analyzed_emails = []
        
        for message in messages:
            email_data = get_email_details(service, message['id'])
            if email_data:
                analysis = analyze_email_content(email_data['subject'], email_data['body'])
                analyzed_emails.append({
                    "id": message['id'],
                    "subject": email_data['subject'],
                    "sender": email_data['sender'],
                    "snippet": email_data['snippet'],
                    "analysis": analysis
                })
        
        return jsonify({
            "total_emails": len(analyzed_emails),
            "emails": analyzed_emails
        })
    
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/manual")
def manual_analysis():
    """Manual email analysis page"""
    return render_template_string(MANUAL_ANALYSIS_TEMPLATE)

@app.route("/analyze", methods=["POST"])
def analyze_manual():
    """Original manual analysis endpoint"""
    try:
        data = request.json
        subject = data.get("subject", "").strip()
        body = data.get("body", "").strip()
        
        analysis = analyze_email_content(subject, body)
        return jsonify(analysis)
    
    except Exception as e:
        return jsonify({"error": str(e)}), 500

def get_email_details(service, message_id):
    """Extract email details from Gmail API response"""
    try:
        message = service.users().messages().get(userId='me', id=message_id).execute()
        
        headers = message['payload'].get('headers', [])
        subject = next((h['value'] for h in headers if h['name'] == 'Subject'), 'No Subject')
        sender = next((h['value'] for h in headers if h['name'] == 'From'), 'Unknown Sender')
        date = next((h['value'] for h in headers if h['name'] == 'Date'), 'Unknown Date')
        
        # Extract email body
        body = extract_email_body(message['payload'])
        snippet = message.get('snippet', '')
        
        return {
            "id": message_id,
            "subject": subject,
            "sender": sender,
            "date": date,
            "body": body,
            "snippet": snippet
        }
    
    except Exception as e:
        print(f"Error getting email details: {str(e)}")
        return None

def extract_email_body(payload):
    """Extract text body from email payload"""
    body = ""
    
    if 'parts' in payload:
        for part in payload['parts']:
            if part['mimeType'] == 'text/plain':
                if 'data' in part['body']:
                    body = base64.urlsafe_b64decode(part['body']['data']).decode('utf-8')
                    break
    else:
        if payload['mimeType'] == 'text/plain':
            if 'data' in payload['body']:
                body = base64.urlsafe_b64decode(payload['body']['data']).decode('utf-8')
    
    return body[:1000]  # Limit body length

def analyze_email_content(subject, body):
    """Analyze email content (same logic as before)"""
    text_to_analyze = f"{subject} {body}".lower()
    
    if any(word in text_to_analyze for word in ["urgent", "asap", "immediately", "deadline", "emergency"]):
        urgency = "High"
        action = "Reply immediately - this is urgent!"
    elif any(word in text_to_analyze for word in ["soon", "meeting", "call", "important"]):
        urgency = "Medium" 
        action = "Reply within a few hours"
    else:
        urgency = "Low"
        action = "Reply when convenient"
    
    # Generate summary
    if subject:
        summary = f"Email about: {subject}"
    elif body:
        first_sentence = body.split('.')[0].strip()
        if len(first_sentence) > 80:
            first_sentence = first_sentence[:80] + "..."
        summary = f"Email content: {first_sentence}"
    else:
        summary = "Empty email"
    
    return {
        "urgency": urgency,
        "summary": summary,
        "action": action
    }

def credentials_to_dict(credentials):
    """Convert credentials to dictionary for session storage"""
    return {
        'token': credentials.token,
        'refresh_token': credentials.refresh_token,
        'token_uri': credentials.token_uri,
        'client_id': credentials.client_id,
        'client_secret': credentials.client_secret,
        'scopes': credentials.scopes
    }

# HTML Templates
EMAIL_LIST_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <title>Gmail Email Analysis</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 20px; }
        .email { border: 1px solid #ddd; margin: 10px 0; padding: 15px; border-radius: 5px; }
        .urgency-high { border-left: 4px solid #dc3545; }
        .urgency-medium { border-left: 4px solid #ffc107; }
        .urgency-low { border-left: 4px solid #28a745; }
        .urgency-badge { padding: 2px 8px; border-radius: 10px; font-size: 12px; }
        .high { background: #dc3545; color: white; }
        .medium { background: #ffc107; color: black; }
        .low { background: #28a745; color: white; }
    </style>
</head>
<body>
    <h1>📧 Your Recent Emails Analysis</h1>
    <a href="/sync-emails">🔄 Sync Recent Emails (API)</a> | 
    <a href="/">🏠 Home</a>
    
    {% for email in emails %}
    <div class="email urgency-{{ email.analysis.urgency.lower() }}">
        <h3>{{ email.subject }}</h3>
        <p><strong>From:</strong> {{ email.sender }}</p>
        <p><strong>Date:</strong> {{ email.date }}</p>
        <p><strong>Snippet:</strong> {{ email.snippet }}</p>
        
        <div style="background: #f8f9fa; padding: 10px; margin-top: 10px; border-radius: 3px;">
            <h4>📊 Analysis:</h4>
            <p><strong>Urgency:</strong> <span class="urgency-badge {{ email.analysis.urgency.lower() }}">{{ email.analysis.urgency }}</span></p>
            <p><strong>Summary:</strong> {{ email.analysis.summary }}</p>
            <p><strong>Action:</strong> {{ email.analysis.action }}</p>
        </div>
    </div>
    {% endfor %}
</body>
</html>
"""

MANUAL_ANALYSIS_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <title>Manual Email Analysis</title>
    <style>
        body { font-family: Arial, sans-serif; max-width: 800px; margin: 0 auto; padding: 20px; }
        .container { background: white; padding: 30px; border-radius: 10px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }
        input[type="text"], textarea { width: 100%; padding: 12px; border: 2px solid #ddd; border-radius: 6px; box-sizing: border-box; margin: 5px 0; }
        textarea { height: 120px; }
        button { background-color: #007bff; color: white; padding: 12px 30px; border: none; border-radius: 6px; cursor: pointer; width: 100%; margin-top: 10px; }
        .result { margin-top: 30px; padding: 20px; background-color: #f8f9fa; border-radius: 6px; }
    </style>
</head>
<body>
    <div class="container">
        <h1>📝 Manual Email Analysis</h1>
        <a href="/">🏠 Home</a> | <a href="/emails">📧 Gmail Emails</a>
        
        <form id="emailForm">
            <label>Email Subject:</label>
            <input type="text" id="subject" placeholder="Enter email subject...">
            
            <label>Email Body:</label>
            <textarea id="body" placeholder="Enter email body..."></textarea>
            
            <button type="submit">Analyze Email</button>
        </form>
        
        <div id="result" style="display: none;"></div>
    </div>
    
    <script>
        document.getElementById('emailForm').addEventListener('submit', async function(e) {
            e.preventDefault();
            
            const subject = document.getElementById('subject').value;
            const body = document.getElementById('body').value;
            const resultDiv = document.getElementById('result');
            
            try {
                const response = await fetch('/analyze', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ subject, body })
                });
                
                const data = await response.json();
                
                resultDiv.innerHTML = `
                    <h3>📊 Analysis Results</h3>
                    <p><strong>Urgency:</strong> ${data.urgency}</p>
                    <p><strong>Summary:</strong> ${data.summary}</p>
                    <p><strong>Action:</strong> ${data.action}</p>
                `;
                resultDiv.style.display = 'block';
            } catch (error) {
                resultDiv.innerHTML = `<p style="color: red;">Error: ${error.message}</p>`;
                resultDiv.style.display = 'block';
            }
        });
    </script>
</body>
</html>
"""

if __name__ == "__main__":
    os.environ['OAUTHLIB_INSECURE_TRANSPORT'] = '1'  # Only for development
    print("🚀 Starting Gmail-Integrated Smart Email Assistant...")
    print("📍 Server: http://127.0.0.1:5000")
    print("⚠️  Make sure you have credentials.json file!")
    app.run(debug=True, host='127.0.0.1', port=5000)