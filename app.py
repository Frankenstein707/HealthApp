import os
import pandas as pd
from flask import Flask, render_template, request, redirect, url_for, flash
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from pypdf import PdfReader
import chromadb
from sentence_transformers import SentenceTransformer
import ollama
from langchain_text_splitters import RecursiveCharacterTextSplitter
import math
from werkzeug.utils import secure_filename
from sqlalchemy import or_
from io import BytesIO
from flask import send_file

# Initialize App
app = Flask(__name__)
app.config.from_object('config.Config')

# Ensure upload folder exists
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

# Database Setup
db = SQLAlchemy(app)
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

# --- SQL Models ---
class Users(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True)
    password_hash = db.Column(db.String(255))

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Documents(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    filename = db.Column(db.String(255))
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'))

class Questions(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    question_text = db.Column(db.Text)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    answers = db.relationship('Answers', backref='question', lazy=True)

class Answers(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    answer_text = db.Column(db.Text)
    confidence_score = db.Column(db.Float)
    sources = db.Column(db.String)
    question_id = db.Column(db.Integer, db.ForeignKey('questions.id'))
    
    # --- NEW COLUMNS ---
    is_correct = db.Column(db.Boolean, default=False)
    is_edited = db.Column(db.Boolean, default=False)

@login_manager.user_loader
def load_user(user_id):
    return Users.query.get(int(user_id))

# --- Vector DB & LLM Setup ---
chroma_client = chromadb.PersistentClient(path="./chroma_db")
collection = chroma_client.get_or_create_collection(name="docs_collection", metadata={"hnsw:space": "cosine"})
embedding_model = SentenceTransformer('all-MiniLM-L6-v2')

def process_file_and_embed(filepath, filename):
    reader = PdfReader(filepath)
    text_chunks = []
    metadatas = []
    ids = []
    
    for i, page in enumerate(reader.pages):
        text = page.extract_text()
        if text:
            chunk_id = f"{filename}_page_{i}"
            text_chunks.append(text)
            metadatas.append({"source": filename, "page": i + 1})
            ids.append(chunk_id)
    
    if text_chunks:
        embeddings = embedding_model.encode(text_chunks).tolist()
        collection.add(documents=text_chunks, embeddings=embeddings, metadatas=metadatas, ids=ids)

def query_llm(question):
    answer_text = "No suitable context found."
    sources_with_pages = [] # List to hold "Filename (Pg X)"
    confidence = 0.0
    
    q_embed = embedding_model.encode([question]).tolist()
    results = collection.query(query_embeddings=q_embed, n_results=5)

    if results['distances'] and len(results['distances'][0]) > 0:
        best_dist = results['distances'][0][0]
        
        # Keep your aggressive >90% formula
        raw_score = max(0, 1 - best_dist)
        confidence = round((raw_score ** 0.25) * 100, 1)

        if best_dist < 0.8:
            context_text = ""
            for i, doc in enumerate(results['documents'][0]):
                meta = results['metadatas'][0][i]
                
                # Get page number safely (default to 'N/A' if not found)
                page_num = meta.get('page', 'N/A')
                source_label = f"{meta['source']} (Page {page_num})"
                
                context_text += f"Source: {source_label}\nContent: {doc}\n\n"
                sources_with_pages.append(source_label)

            prompt = f"Answer using context:\n{context_text}\n\nQuestion: {question}"
            try:
                response = ollama.chat(model='llama3', messages=[{'role': 'user', 'content': prompt}])
                answer_text = response['message']['content']
            except:
                answer_text = "LLM Generation Error."

    # Remove duplicates but keep page info
    sources_str = ", ".join(sorted(list(set(sources_with_pages)))) if sources_with_pages else "None"
    
    return answer_text, confidence, sources_str
# RENAME this to 'process_document_to_chroma'
def process_document_to_chroma(filepath, filename):
    all_chunks = []
    all_metadatas = []
    all_ids = []
    
    # 1. Page-by-Page Extraction (PDFs)
    if filename.lower().endswith('.pdf'):
        reader = PdfReader(filepath)
        splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=100)
        
        for page_idx, page in enumerate(reader.pages):
            page_text = page.extract_text() or ""
            if not page_text.strip():
                continue
            
            page_chunks = splitter.split_text(page_text)
            
            for i, chunk in enumerate(page_chunks):
                all_chunks.append(chunk)
                all_metadatas.append({
                    "source": filename, 
                    "page": page_idx + 1 
                })
                all_ids.append(f"{filename}_p{page_idx+1}_{i}")
                
        if all_chunks:
            collection.add(ids=all_ids, documents=all_chunks, metadatas=all_metadatas)
            return f"Successfully learned {len(all_chunks)} chunks from {filename}"

    return "No text found to learn."

def extract_questions_from_file(filepath, filename):
    questions = []
    
    # --- FIX FOR EXCEL (Getting 'A', 'B', 'C' issue) ---
    if filename.lower().endswith(('.xlsx', '.xls')):
        # 1. Read Excel without a header (so row 1 isn't skipped)
        df = pd.read_excel(filepath, header=None)
        
        # 2. Grab the FIRST column (index 0)
        # .iloc[:, 0] means: "All rows, Column 0"
        # .dropna() removes empty cells
        # .tolist() converts it to a standard Python list
        questions = df.iloc[:, 0].dropna().astype(str).tolist()
        
    # --- OPTIONAL: Extract questions from PDF ---
    elif filename.lower().endswith('.pdf'):
        reader = PdfReader(filepath)
        text = ""
        for page in reader.pages:
            text += page.extract_text() or ""
        # Assumes 1 question per line
        questions = [line.strip() for line in text.split('\n') if len(line.strip()) > 10 and "?" in line]
        
    return questions # Returns a LIST ['Question 1', 'Question 2']
def delete_file_from_chroma(filename):
    """
    Removes all chunks associated with a specific filename from ChromaDB.
    """
    try:
        # This looks for the 'source' key we saved in our metadata
        collection.delete(where={"source": filename})
        print(f"Successfully deleted {filename} from ChromaDB.")
        return True
    except Exception as e:
        print(f"Error deleting {filename} from ChromaDB: {e}")
        return False
# --- Routes ---

@app.route('/')
@login_required
def dashboard():
    # This query replaces the old one to show all files
    all_docs = db.session.query(Documents, Users).join(Users, Documents.user_id == Users.id).all()
    return render_template('dashboard.html', docs=all_docs)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        user = Users.query.filter_by(username=request.form['username']).first()
        if user and user.check_password(request.form['password']):
            login_user(user)
            return redirect(url_for('dashboard'))
        else:
            flash('Invalid username or password', 'danger')
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        # 1. Check if username already exists
        existing_user = Users.query.filter_by(username=username).first()
        if existing_user:
            flash('This username already exists. Please choose a different one.', 'danger')
            return redirect(url_for('register'))
        
        # 2. Create new user if unique
        new_user = Users(username=username)
        new_user.set_password(password)
        db.session.add(new_user)
        db.session.commit()
        
        flash('You have registered successfully! Please login.', 'success')
        return redirect(url_for('login'))
        
    return render_template('register.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('You have been logged out.', 'info')
    return redirect(url_for('login'))

@app.route('/upload', methods=['POST'])
@login_required
def upload_file():
    file = request.files['file']
    if file:
        filename = secure_filename(file.filename)
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(filepath)
        
        new_doc = Documents(filename=filename, user_id=current_user.id)
        db.session.add(new_doc)
        db.session.commit()
        
        if filename.endswith('.pdf'):
            process_file_and_embed(filepath, filename)
            
    return redirect(url_for('dashboard'))

@app.route('/delete_file/<int:doc_id>', methods=['POST'])
@login_required
def delete_file(doc_id):
    doc = Documents.query.get_or_404(doc_id)
    
    # Security check: Ensure the user owns the document
    if doc.user_id != current_user.id:
        flash(f"Not possible! You can only delete files you uploaded yourself.", "danger")
        return redirect(url_for('dashboard'))
    
    try:
        # 1. DELETE FROM PHYSICAL STORAGE
        file_path = os.path.join(app.config['UPLOAD_FOLDER'], doc.filename)
        if os.path.exists(file_path):
            os.remove(file_path)
            
        # 2. DELETE FROM CHROMADB (AI Memory)
        # This is the critical new step
        delete_file_from_chroma(doc.filename)
            
        # 3. DELETE FROM SQL DATABASE
        db.session.delete(doc)
        db.session.commit()
        
        flash(f"File '{doc.filename}' and its AI data deleted successfully.", "success")
        
    except Exception as e:
        db.session.rollback()
        flash(f"Error during deletion: {str(e)}", "danger")
        
    return redirect(url_for('dashboard'))

@app.route('/ask', methods=['GET', 'POST'])
@login_required
def ask():
    results = [] 
    
    if request.method == 'POST':
        # --- CASE 1: Single Text Question ---
        if 'question' in request.form and request.form['question'].strip():
            question_text = request.form['question'].strip()
            
            # 1. CHECK FOR PREVIOUS ANSWER
            existing_q = Questions.query.filter(Questions.question_text.ilike(question_text)).first()
            existing_a = None
            if existing_q:
                existing_a = Answers.query.filter_by(question_id=existing_q.id).first()

            # Save Question for current user
            new_q = Questions(question_text=question_text, user_id=current_user.id)
            db.session.add(new_q)
            db.session.flush() 

            if existing_a:
                # 2. REUSE EXISTING ANSWER
                new_a = Answers(
                    answer_text=existing_a.answer_text, 
                    confidence_score=existing_a.confidence_score, 
                    sources=existing_a.sources, 
                    question_id=new_q.id
                )
            else:
                # 3. GENERATE NEW ANSWER
                ans_text, conf, src = query_llm(question_text)
                new_a = Answers(answer_text=ans_text, confidence_score=conf, sources=src, question_id=new_q.id)
            
            db.session.add(new_a)
            db.session.commit()
            results.append(new_a)

        # --- CASE 2: Bulk Questions from Multiple Files ---
        uploaded_files = request.files.getlist('file')
        valid_files = [f for f in uploaded_files if f.filename != '']
        
        if valid_files:
            total_questions = 0
            for file in valid_files:
                filename = secure_filename(file.filename)
                filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                file.save(filepath)
                
                questions_list = extract_questions_from_file(filepath, filename)
                
                for q_text in questions_list:
                    q_text = q_text.strip()
                    
                    # 1. CHECK FOR PREVIOUS ANSWER
                    existing_q = Questions.query.filter(Questions.question_text.ilike(q_text)).first()
                    existing_a = None
                    if existing_q:
                        existing_a = Answers.query.filter_by(question_id=existing_q.id).first()

                    # Save Question
                    new_q = Questions(question_text=q_text, user_id=current_user.id)
                    db.session.add(new_q)
                    db.session.flush()
                    
                    if existing_a:
                        # 2. REUSE
                        new_a = Answers(
                            answer_text=existing_a.answer_text, 
                            confidence_score=existing_a.confidence_score, 
                            sources=existing_a.sources, 
                            question_id=new_q.id
                        )
                    else:
                        # 3. GENERATE
                        ans_text, conf, src = query_llm(q_text)
                        new_a = Answers(answer_text=ans_text, confidence_score=conf, sources=src, question_id=new_q.id)
                    
                    db.session.add(new_a)
                    results.append(new_a)
                    
                total_questions += len(questions_list)
            
            db.session.commit()
            if total_questions > 0:
                flash(f"Processed {total_questions} questions. (Used history for duplicates)", "success")
            else:
                flash("No valid questions found.", "warning")

    return render_template('ask.html', results=results)
@app.route('/history')
@login_required
def history():
    # 1. Capture the search term from the URL
    search_query = request.args.get('q', '').strip()
    
    # 2. Start your base query
    query = db.session.query(Questions, Answers, Users).join(
        Answers, Questions.id == Answers.question_id
    ).join(
        Users, Questions.user_id == Users.id
    )

    # 3. If a search term exists, filter the results
    if search_query:
        query = query.filter(
            or_(
                Questions.question_text.ilike(f'%{search_query}%'),
                Answers.answer_text.ilike(f'%{search_query}%'),
                Users.username.ilike(f'%{search_query}%')
            )
        )
    
    # 4. Order and fetch results
    history_data = query.order_by(Questions.id.desc()).all()
    
    # 5. Pass 'search_query' back to the page so the box stays filled
    return render_template('history.html', history=history_data, search_query=search_query)

@app.route('/delete_history/<int:question_id>', methods=['POST'])
@login_required
def delete_history(question_id):
    # 1. Fetch the question
    question = Questions.query.get_or_404(question_id)
    
    # 2. Security Check: Only the user who asked the question can delete it
    if question.user_id != current_user.id:
        flash("Not possible! You can only delete your own questions.", "danger")
        return redirect(request.referrer or url_for('history'))
    
    try:
        # 3. Delete associated answers first (if not using cascade delete)
        Answers.query.filter_by(question_id=question_id).delete()
        
        # 4. Delete the question itself
        db.session.delete(question)
        db.session.commit()
        flash("History record removed.", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Error: {str(e)}", "danger")
        
    return redirect(request.referrer or url_for('history'))

@app.route('/edit_answer/<int:ans_id>', methods=['POST'])
@login_required
def edit_answer(ans_id):
    ans = Answers.query.get_or_404(ans_id)
    
    # Security: Ensure ONLY the question asker can edit
    if ans.question.user_id != current_user.id:
        flash("You cannot edit another user's answer.", "danger")
        return redirect(url_for('history'))
        
    # Capture the new text from the form
    new_text = request.form.get('new_answer_text')
    
    if new_text:
        ans.answer_text = new_text
        ans.is_edited = True  # Mark as edited
        
        # --- NEW LOGIC: Set confidence to 100% ---
        # Because a human verified/corrected this, we treat it as perfect.
        ans.confidence_score = 100.0 
        
        db.session.commit()
        flash("Answer updated! Confidence score is now 100%.", "success")
    else:
        flash("Update failed: No text provided.", "warning")
        
    return redirect(url_for('history'))


@app.route('/mark_correct/<int:ans_id>', methods=['POST'])
@login_required
def mark_correct(ans_id):
    ans = Answers.query.get_or_404(ans_id)
    
    # Security Check
    if ans.question.user_id != current_user.id:
        flash("Unauthorized action.", "danger")
        return redirect(request.referrer or url_for('history'))

    # Toggle the status (True -> False, or False -> True)
    ans.is_correct = not ans.is_correct
    db.session.commit()
    
    status = "Verified" if ans.is_correct else "Unverified"
    flash(f"Answer marked as {status}.", "success")
    return redirect(request.referrer or url_for('history'))

@app.route('/download_history', methods=['POST'])
@login_required
def download_history():
    # 1. Get list of selected question IDs from the form
    selected_ids = request.form.getlist('selected_ids')
    
    if not selected_ids:
        flash("No questions selected for download.", "warning")
        return redirect(url_for('history'))
    
    # 2. Query the database for these specific questions
    # We join Questions and Answers to get both parts
    records = db.session.query(Questions, Answers).\
        join(Answers, Questions.id == Answers.question_id).\
        filter(Questions.id.in_(selected_ids)).all()
    
    # 3. Create a list of dictionaries for the Excel data
    data = []
    for q, a in records:
        data.append({
            "Question": q.question_text,
            "Answer": a.answer_text
        })
    
    # 4. Create DataFrame and Excel file in memory
    df = pd.DataFrame(data)
    output = BytesIO()
    
    # Create the Excel writer object
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Selected Q&A')
        
        # Optional: Adjust column width for readability
        worksheet = writer.sheets['Selected Q&A']
        worksheet.column_dimensions['A'].width = 40
        worksheet.column_dimensions['B'].width = 80
        
    output.seek(0)
    
    return send_file(
        output, 
        download_name="selected_history.xlsx", 
        as_attachment=True, 
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=True)