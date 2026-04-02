from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify
from sqlalchemy import create_engine, Column, Integer, String, Text, ForeignKey, DateTime
from sqlalchemy.orm import relationship, sessionmaker, declarative_base
from authlib.integrations.flask_client import OAuth
from datetime import datetime
import hashlib
import pandas as pd 
import difflib 
import os

app = Flask(__name__)
app.secret_key = "college_helpdesk_secure_key"

# --- GOOGLE OAUTH SETUP ---
oauth = OAuth(app)
google = oauth.register(
    name='google',
    client_id='YOUR_CLIENT_ID',
    client_secret='YOUR_CLIENT_SECRET',
    server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
    client_kwargs={'scope': 'openid email profile'}
)

# --- DATABASE SETUP ---
Base = declarative_base()
engine = create_engine('sqlite:///college_bot.db', connect_args={"check_same_thread": False})
Session = sessionmaker(bind=engine)
db = Session()

class User(Base):
    __tablename__ = 'users'
    id = Column(Integer, primary_key=True)
    email = Column(String(100), unique=True, nullable=False)
    full_name = Column(String(100))
    password_hash = Column(String(128))
    role = Column(String(20), default="user")

class ChatSession(Base):
    __tablename__ = 'chat_sessions'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'))
    title = Column(String(100), default="New Chat")
    created_at = Column(DateTime, default=datetime.utcnow)
    messages = relationship("Message", backref="session", cascade="all, delete-orphan")

class Message(Base):
    __tablename__ = 'messages'
    id = Column(Integer, primary_key=True)
    session_id = Column(Integer, ForeignKey('chat_sessions.id'))
    sender = Column(String(10)) 
    content = Column(Text)
    timestamp = Column(DateTime, default=datetime.utcnow)

Base.metadata.create_all(engine)

# --- BOT LOGIC ---
def get_bot_response(user_query):
    base_path = os.path.dirname(os.path.abspath(__file__))
    faq_path = os.path.join(base_path, 'faq.csv')
    
    # Pre-processing for clean matching
    user_input = user_query.lower().strip()
    
    # 1. Feature: Unique Greeting Responses
    greeting_map = {
        "hi": "Hello! I am your College Assistant. How can I help you with admissions, fees, or courses today?",
        "hello": "Hello! I am your College Assistant. How can I help you with admissions, fees, or courses today?",
        "hey": "Hello! I am your College Assistant. How can I help you with admissions, fees, or courses today?",
        "hii": "Hello! I am your College Assistant. How can I help you with admissions, fees, or courses today?",
        "hey there": "Hello! I am your College Assistant. How can I help you with admissions, fees, or courses today?"
    }

    if user_input in greeting_map:
        return greeting_map[user_input]

    # 2. FAQ Logic with strict similarity threshold (0.6)
    try:
        df = pd.read_csv(faq_path, encoding='latin1')
        questions = df['question'].tolist()
        
        # cutoff=0.6 ensures the bot won't guess on random math or off-topic queries
        matches = difflib.get_close_matches(user_input, [q.lower() for q in questions], n=1, cutoff=0.6)
        
        if matches:
            match_index = [q.lower() for q in questions].index(matches[0])
            return df.iloc[match_index]['answer']
        
        # 3. Confused Fallback Response
        return "I'm sorry, I'm a College Helpdesk bot and I don't have information on that. Please ask about admissions, fees, or courses."
    
    except Exception as e:
        return f"System error: {str(e)}"

def hash_pw(password):
    return hashlib.sha256(password.encode()).hexdigest()

# --- ROUTES ---

@app.route('/', methods=['GET', 'POST'])
def login_page():
    if request.method == 'POST':
        form_type = request.form.get('form_type')
        
        if form_type == 'signup':
            email = request.form.get('email')
            name = request.form.get('full_name')
            pw = request.form.get('password')
            role = request.form.get('role', 'user')
            
            if db.query(User).filter_by(email=email).first():
                flash("Email already registered!", "warning")
                return redirect(url_for('login_page'))
            
            db.add(User(email=email, full_name=name, password_hash=hash_pw(pw), role=role))
            db.commit()
            flash("Account created! Please sign in.", "success")
            return redirect(url_for('login_page'))

        elif form_type == 'login':
            email = request.form.get('email')
            pw = hash_pw(request.form.get('password'))
            role = request.form.get('role')
            user = db.query(User).filter_by(email=email, password_hash=pw, role=role).first()
            if user:
                session['user_id'] = user.id
                return redirect(url_for('chatbot'))
            flash("Invalid Credentials.", "danger")
            return redirect(url_for('login_page'))

    return render_template('login.html')

@app.route('/google_signup')
def google_signup():
    redirect_uri = url_for('google_auth', _external=True)
    return google.authorize_redirect(redirect_uri)

@app.route('/google/auth')
def google_auth():
    token = google.authorize_access_token()
    user_info = google.get('https://www.googleapis.com/oauth2/v1/userinfo').json()
    email, name = user_info['email'], user_info['name']
    user = db.query(User).filter_by(email=email).first()
    if not user:
        user = User(email=email, full_name=name, password_hash="google_oauth", role="user")
        db.add(user); db.commit()
    session['user_id'] = user.id
    return redirect(url_for('chatbot'))

@app.route('/chatbot')
@app.route('/chatbot/<int:chat_id>')
def chatbot(chat_id=None):
    if 'user_id' not in session: return redirect(url_for('login_page'))
    user = db.query(User).get(session['user_id'])
    history = db.query(ChatSession).filter_by(user_id=user.id).order_by(ChatSession.created_at.desc()).all()
    
    if chat_id:
        chat_session = db.query(ChatSession).filter_by(id=chat_id, user_id=user.id).first()
    else:
        chat_session = db.query(ChatSession).filter_by(user_id=user.id).order_by(ChatSession.created_at.desc()).first()

    if not chat_session:
        chat_session = ChatSession(user_id=user.id)
        db.add(chat_session); db.commit(); db.refresh(chat_session)
        return redirect(url_for('chatbot', chat_id=chat_session.id))

    session['current_chat_id'] = chat_session.id
    messages = db.query(Message).filter_by(session_id=chat_session.id).order_by(Message.timestamp.asc()).all()
    return render_template('chatbot.html', user=user, messages=messages, history=history, current_chat_id=chat_session.id)

@app.route('/send_ajax', methods=['POST'])
def send_ajax():
    if 'user_id' not in session: return jsonify({"error": "Unauthorized"}), 401
    user_query = request.form.get('user_query')
    chat_id = session.get('current_chat_id')
    
    if user_query and chat_id:
        chat_session = db.query(ChatSession).get(chat_id)
        if chat_session.title == "New Chat":
            chat_session.title = (user_query[:25] + '...') if len(user_query) > 25 else user_query
        db.add(Message(session_id=chat_id, sender='user', content=user_query))
        response_text = get_bot_response(user_query)
        db.add(Message(session_id=chat_id, sender='bot', content=response_text))
        db.commit()
        return jsonify({"response": response_text, "title": chat_session.title})
    return jsonify({"error": "No query"}), 400

@app.route('/delete_chat/<int:chat_id>')
def delete_chat(chat_id):
    if 'user_id' not in session: return redirect(url_for('login_page'))
    chat = db.query(ChatSession).filter_by(id=chat_id, user_id=session['user_id']).first()
    if chat:
        db.delete(chat); db.commit()
    return redirect(url_for('chatbot'))

@app.route('/new_chat')
def new_chat():
    if 'user_id' in session:
        new_sess = ChatSession(user_id=session['user_id'])
        db.add(new_sess); db.commit()
        return redirect(url_for('chatbot', chat_id=new_sess.id))
    return redirect(url_for('login_page'))

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login_page'))

if __name__ == '__main__':
    app.run(debug=True)