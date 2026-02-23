import os

class Config:
    SECRET_KEY = 'secret-key-goes-here'
    
    # Try the SQLEXPRESS version first as it's the most common for students
    # If it fails, remove the "\\SQLEXPRESS" part
    SQLALCHEMY_DATABASE_URI = (
        "mssql+pyodbc://@FRANKENSTEIN\SQLEXPRESS/HealthAppDB?"
        "driver=ODBC+Driver+17+for+SQL+Server&trusted_connection=yes&TrustServerCertificate=yes"
    )
    
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    UPLOAD_FOLDER = os.path.join(os.getcwd(), 'uploads')