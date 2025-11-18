from langgraph.graph import MessagesState
from langchain.agents import create_agent
from langgraph.types import interrupt
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import START, END,StateGraph
from typing import TypedDict, Annotated, Literal

from dotenv import load_dotenv
import os
import json

from prompts.system_prompts import SYSTEM_PROMPT_EMAIL_COMPOSER_V1 as SYSTEM_PROMPT_EMAIL_COMPOSER
from agent.email_agent_tool import read_sheet_by_current_date, send_email_to_contacts, send_email_to_contacts_in_batch

load_dotenv()

OPEN_AI_MODEL = os.getenv("OPEN_AI_MODEL", "gpt-4.1-mini")

class AgentState(MessagesState):
    recipients: list[dict]
    email_subject: str
    email_body: str
    approval_status: Literal["pending", "approved", "rejected"] | None


def contact_reader(state: AgentState):
    sys_msg = SystemMessage(content="""You are a helpful assistant tasked with read google sheet by current date,
    You can use the given tool to read contact from google sheet""")

    contact_reader_agent = create_agent(model=OPEN_AI_MODEL,tools=[read_sheet_by_current_date])
    result = contact_reader_agent.invoke({
    "messages": [
        sys_msg,
        *state["messages"]
    ]
})
    return {"recipients": result["messages"]}

def email_composer(state: AgentState):
    email_body = state.get("email_body", None)
    subject_line = state.get("email_subject", None)
    
    if email_body and subject_line:
        print("Email body and subject already present in state. Skipping composition.")
        return {"email_body": email_body, "email_subject": subject_line,"approval_status":"pending"}
    
    email_composer_agent = create_agent(model=OPEN_AI_MODEL)
    result = email_composer_agent.invoke({"messages": [SYSTEM_PROMPT_EMAIL_COMPOSER]})
    
    messages = result.get("messages", [])
    if not messages:
            return None
        
        # Get the last AI message
    last_message = messages[-1]
        
        # Parse the content
    content = last_message.content
    email_data = json.loads(content)
    email_body = email_data["Email_Body"]
    email_subject = email_data["Subject_Line_Options"]

    return {"email_body": email_body, "email_subject": email_subject,"approval_status":"pending"}

def request_approval(state: AgentState):
    # State already has email content
    email_subject = state.get("email_subject")
    email_body = state.get("email_body")
    
    if not email_subject or not email_body:
        print("❌ No email content to approve")
        return {"approval_status": "rejected"}

    isApproved = interrupt("Do you approve this email Body?")
    print("is approved the email")
    print(isApproved)

    if isinstance(isApproved, bool) and isApproved :
        return {"email_body": email_body, "email_subject": email_subject,"approval_status":"approved"}

    return {"email_body": email_body, "email_subject": email_subject,"approval_status":"rejected"}

def email_sender(state: AgentState):
   #result = email_agent.invoke({"messages": state["recipients"]})
   recipients = state["recipients"]
   email_body = state["email_body"]
   email_subject = state["email_subject"]
   approval_status = state["approval_status"]

   if approval_status is None or approval_status == "pending" or approval_status == "rejected":
       print("Email not approved or body/subject missing. Skipping email sending.")
       return {"messages": [SystemMessage(content="Email sending skipped: email body is not approved or missing.")]}

   sys_msg2 = SystemMessage(content="""You are a helpful assistant tasked with tool to send email. Your job is to greet user if email is sent
    successfully otherwise respond with proper error message.
    here is the list of recipients, email_body and email_subject: """)
   
   email_sender_agent = create_agent(model=OPEN_AI_MODEL,tools=[send_email_to_contacts_in_batch])
   result = email_sender_agent.invoke({
    "messages": [
        sys_msg2,
        *recipients, # Unpack recipients list
        # Pass body and subject directly, not unpacked
        SystemMessage(content=f"Subject: {email_subject}"),
        SystemMessage(content=f"Body: {email_body}")
    ]
})
   return {"messages": result["messages"]}

def create_email_agent_workflow():
    graph = StateGraph(AgentState)

    graph.add_node("contact_reader", contact_reader)
    graph.add_node("email_composer", email_composer)
    graph.add_node("request_approval", request_approval)
    graph.add_node("email_sender", email_sender)

    graph.add_edge(START, "contact_reader")
    graph.add_edge("contact_reader", "email_composer")
    graph.add_edge("email_composer", "request_approval")
    graph.add_edge("request_approval", "email_sender")
    graph.add_edge("email_sender", END)
    
    return graph


if __name__ == "__main__":
    # Test the function
    test_date = "1/11/2025"
    contacts = read_sheet_by_current_date(test_date)
    print(contacts)