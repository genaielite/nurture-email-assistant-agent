from langchain_core.tools import tool
import pandas as pd
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from dotenv import load_dotenv
import os


load_dotenv()

SENDER_EMAIL = os.getenv("SENDER_EMAIL", "")
SMTP_SERVER = os.getenv("SMTP_SERVER", "")
SMTP_PORT = os.getenv("SMTP_PORT", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")

SHEET_URL = os.getenv("GOOGLE_SHEET_URL", "")
NAME_COL = os.getenv("SHEET_FIRST_NAME_COLUMN", "")
EMAIL_COL = os.getenv("SHEET_EMAIL_COLUMN", "")
DATE_COL = os.getenv("SHEET_DATE_COLUMN", "")

subject=os.getenv("subject", "")
webinar_date=os.getenv("webinar_date", "")
webinar_time=os.getenv("webinar_time", "")
registration_link=os.getenv("registration_link", "")
sender_name=os.getenv("sender_name", "")
sender_title=os.getenv("sender_title", "")
batch_size=int(os.getenv("batch_size", "50"))

@tool
def read_sheet_by_current_date(target_date: str):
    """
    Read Google Sheet and filter by date

    Args:
        target_date: Date to filter by (e.g., '2024-11-08')

    Returns:
        List of dicts with name and email
    """

    try:

        df = pd.read_csv(SHEET_URL)
        print("Sheet read successfully.")

        df['datetimeObj'] = pd.to_datetime(df[DATE_COL], format='%d/%m/%Y, %I:%M:%S %p')
        start = pd.to_datetime(target_date, format='%d/%m/%Y, %I:%M:%S %p')
        #end = start + pd.DateOffset(days=1)
        filtered = df[(df['datetimeObj'] >= start)]
        print(f"Filtered rows count: {len(filtered)}")
        # Extract contacts
        contacts = []
        for _, row in filtered.iterrows():
            if pd.notna(row[NAME_COL]) and pd.notna(row[EMAIL_COL]):
                contacts.append({
                    'name': str(row[NAME_COL]),
                    'email': str(row[EMAIL_COL])
                })

        print("Contacts:-----------------")
        print(f" contact size : {len(contacts)}")
        print(contacts)

        return contacts

    except Exception as e:
        print(f"Error reading sheet: {str(e)}")
        return {
            "status": "error",
            "message": f"Error reading sheet: {str(e)}"
        }


@tool
def send_email_to_contacts(
    recipients: list[dict],
    subject: str, 
    body: str
) -> dict:
    """
    Send emails to a list of contacts

    Args:
        recipients: List of dicts with 'name' and 'email' keys
        subject: Email subject line
        body: Email body content
        body_type: Email body type - "plain" or "html" (default: "plain")

    Returns:
        Dictionary with send status and results
    """

    body_type: str = "html"

    try:
        if not SMTP_PASSWORD:
            return {
                "status": "error",
                "message": "SMTP_PASSWORD environment variable not set"
            }

        if not body:
            return {
                "status": "error",
                "message": "Email Body is valid, pls check!"
            }

        results = []
        successful = 0
        failed = 0

        # Connect to SMTP server
        with smtplib.SMTP(SMTP_SERVER, SMTP_PORT) as server:
            server.starttls()
            print("🔐 Logging into SMTP server...")
            server.login(SENDER_EMAIL, SMTP_PASSWORD)
            print("✅ Logged in successfully.")

            for recipient in recipients:
                try:
                    name = recipient.get('name', 'User')
                    email = recipient.get('email', '')

                    if not email:
                        results.append({
                            "name": name,
                            "email": email,
                            "status": "skipped",
                            "reason": "No email address"
                        })
                        continue

                    # Create message
                    msg = MIMEMultipart('alternative')
                    msg['Subject'] = subject
                    msg['From'] = SENDER_EMAIL
                    msg['Bcc'] = email

                    # Personalize body with name
                    #body = create_email_body_html(name)
                    #body = "This is Testing Email, Ignore it"
                    #personalized_body = body.replace("{name}", name)

                    # Attach body
                    if body_type == "html":
                        msg.attach(MIMEText(body, 'html'))
                    else:
                        msg.attach(MIMEText(body, 'plain'))

                    # Send email
                    server.send_message(msg)

                    results.append({
                        "name": name,
                        "email": email,
                        "status": "sent"
                    })
                    successful += 1

                except Exception as e:
                    results.append({
                        "name": recipient.get('name', 'Unknown'),
                        "email": recipient.get('email', 'Unknown'),
                        "status": "failed",
                        "error": str(e)
                    })
                    failed += 1

        return {
            "status": "success",
            "total_recipients": len(recipients),
            "successful": successful,
            "failed": failed,
            "results": results
        }

    except Exception as e:
        return {
            "status": "error",
            "message": f"SMTP connection error: {str(e)}"
        }
    

@tool
def send_email_to_contacts_in_batch(
    recipients: list[dict],
    subject: str, 
    body: str
) -> dict:
    """
    Send emails to a list of contacts

    Args:
        recipients: List of dicts with 'name' and 'email' keys
        subject: Email subject line
        body: Email body content
        body_type: Email body type - "plain" or "html" (default: "plain")

    Returns:
        Dictionary with send status and results
    """

    body_type: str = "html"

    results = []
    
    # 1. Validate and collect all email addresses
    valid_recipients = []
    for recipient in recipients:
        name = recipient.get('name', 'User')
        email = recipient.get('email', '').strip()
        
        if not email:
            results.append({
                "name": name,
                "email": email,
                "status": "skipped",
                "reason": "No email address"
            })
            continue
        
        if '@' not in email or '.' not in email.split('@')[1]:
            results.append({
                "name": name,
                "email": email,
                "status": "skipped",
                "reason": "Invalid email format"
            })
            continue
        
        valid_recipients.append(recipient)
    
    if not valid_recipients:
        return {
            "total": len(recipients),
            "sent": 0,
            "failed": 0,
            "skipped": len(results),
            "batches_sent": 0,
            "results": results
        }
    
    # 2. Split into batches
    batches = [
        valid_recipients[i:i + batch_size] 
        for i in range(0, len(valid_recipients), batch_size)
    ]
    
    sent_count = 0
    failed_count = 0
    
    # 3. Send each batch
    for batch_num, batch in enumerate(batches, 1):
        try:
            # Get email addresses from this batch
            batch_emails = [r.get('email') for r in batch]
            
            # Create message for this batch
            msg = MIMEMultipart('alternative')
            msg['Subject'] = subject
            msg['From'] = SENDER_EMAIL
            #msg['To'] = SENDER_EMAIL
            msg['Bcc'] = ', '.join(batch_emails)
            
            # Attach body
            if body_type == "html":
                msg.attach(MIMEText(body, 'html'))
            else:
                msg.attach(MIMEText(body, 'plain'))
            
            # Send this batch
            with smtplib.SMTP(SMTP_SERVER, SMTP_PORT) as server:
                server.starttls()
                server.login(SENDER_EMAIL, SMTP_PASSWORD)
                server.sendmail(SENDER_EMAIL, batch_emails, msg.as_string())
            
            # Mark batch as sent
            for recipient in batch:
                results.append({
                    "name": recipient.get('name', 'User'),
                    "email": recipient.get('email'),
                    "status": "sent",
                    "batch": batch_num,
                    "reason": None
                })
                sent_count += 1
            
            # Optional: Add delay between batches to avoid rate limits
            import time
            if batch_num < len(batches):
                time.sleep(1)  # 1 second delay between batches
                
        except Exception as e:
            # Mark batch as failed
            for recipient in batch:
                results.append({
                    "name": recipient.get('name', 'User'),
                    "email": recipient.get('email'),
                    "status": "failed",
                    "batch": batch_num,
                    "reason": str(e)
                })
                failed_count += 1
            
            print(f"Batch {batch_num} failed: {str(e)}")
            continue
    
    return {
        "total": len(recipients),
        "sent": sent_count,
        "failed": failed_count,
        "skipped": len(recipients) - len(valid_recipients),
        "batches_sent": len(batches),
        "batch_size": batch_size,
        "results": results
    }