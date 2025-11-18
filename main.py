from fastapi import FastAPI, Depends, HTTPException, BackgroundTasks
from contextlib import asynccontextmanager
from typing import List, Literal, Optional
from pydantic import BaseModel
import logging
from datetime import datetime
from dotenv import load_dotenv
import uvicorn

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command
from langsmith import Client, traceable
from agent.email_agent import create_email_agent_workflow

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Global graph instance
_compiled_graph = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application lifespan manager.
    """
    global _compiled_graph
    
    logger.info("🚀 Application startup - Compiling graph...")
    start_time = datetime.now()
    
    try:
        # Initialize a client
        langsmith_client = Client()
        
        # Compile graph ONCE
        checkpointer = MemorySaver()
        _compiled_graph = create_email_agent_workflow().compile(checkpointer=checkpointer)
        
        compilation_time = (datetime.now() - start_time).total_seconds()
        logger.info(f"✅ Graph compiled in {compilation_time:.2f}s")
        
        # Additional startup tasks
        # - Warm up database connections
        # - Load models/embeddings
        # - Initialize caches
        
        yield  # Application runs
        
    finally:
        # Cleanup
        logger.info("👋 Application shutdown - Cleaning up...")
        _compiled_graph = None

# Create FastAPI app
app = FastAPI(
    title="Email Assistant Agent API",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc"
)

# Middleware for logging
@app.middleware("http")
async def log_requests(request, call_next):
    """Log all requests."""
    logger.info(f"Request: {request.method} {request.url.path}")
    response = await call_next(request)
    logger.info(f"Response: {response.status_code}")
    return response

def get_compiled_graph():
    """Dependency to get the compiled graph."""
    if _compiled_graph is None:
        raise HTTPException(
            status_code=503,
            detail="Graph not initialized"
        )
    return _compiled_graph

@app.get("/health")
async def health_check(graph=Depends(get_compiled_graph)):
    """
    Health check endpoint.
    Verifies that graph is compiled and ready.
    """
    return {
        "status": "healthy",
        "graph_ready": graph is not None,
        "timestamp": datetime.utcnow().isoformat()
    }


class EmailRequest(BaseModel):
    """Request to generate email."""
    date: str
    user_id: str = None
    email_body: Optional[str] = None
    subject_line: Optional[str] = None


class ApprovalRequest(BaseModel):
    """Approval decision."""
    user_id: str
    approved: bool


class EmailResponse(BaseModel):
    """Email generation response."""
    user_id: str
    status: Literal["pending_approval", "approved", "rejected", "sent"]
    email_subject: Optional[List[str]] = None
    email_body_preview: Optional[str] = None
    message: str

@traceable
@app.post("/generate-email", response_model=EmailResponse)
async def generate_email(email_request: EmailRequest, graph=Depends(get_compiled_graph)):
    
    thread_id = email_request.user_id
    email_body = email_request.email_body
    subject_line = email_request.subject_line
    
    config = {
        "configurable": {
            "thread_id": thread_id
        }
    }
    
    try:
        # Invoke graph - will interrupt at approval node
        result = _compiled_graph.invoke(
            {
                "messages": [email_request.date],
                "email_body": email_body,
                "subject_line": subject_line
            },
            config=config
        )
        
        # Get current state
        state = _compiled_graph.get_state(config)
        values = state.values

        #print("Email generation state values:")
        #print(values)
        #print(result.get("approval_status", "unkwnown status"))
        
        # Check if waiting for approval
        if values.get("approval_status") == "pending":
            return EmailResponse(
                user_id=thread_id,
                status="pending_approval",
                email_subject=values.get("email_subject"),
                email_body_preview=values.get("email_body", ""),
                message="Email generated. Please review and approve."
            )
        
        return EmailResponse(
            thread_id=thread_id,
            status=values.get("approval_status", "unknown"),
            message="Email workflow completed."
        )
        
    except Exception as e:
        raise HTTPException(500, f"Failed to generate email: {str(e)}")

@traceable    
@app.post("/approve-email", response_model=EmailResponse)
async def approve_email(request: ApprovalRequest):
    """
    Approve or reject generated email.
    
    Resumes the interrupted workflow with approval decision.
    """
    
    config = {
        "configurable": {
            "thread_id": request.user_id
        }
    }
    
    try:
        # Get current state to verify it's waiting for approval
        state = _compiled_graph.get_state(config)
        
        if state.values.get("approval_status") != "pending":
            raise HTTPException(
                400,
                "No pending approval for this thread"
            )
        
        # Resume with approval decision
        final_state = _compiled_graph.invoke(Command(resume=request.approved),config=config)

        message = (
            "Email sent successfully!" 
            if request.approved 
            else f"Email rejected. {request.feedback or ''}"
        )

        status = "sent" if request.approved else "rejected"
        
        return EmailResponse(
            user_id=request.user_id,
            status=status,
            email_body_preview=final_state.get("email_body", "")[:100],
            email_subject=final_state.get("email_subject"),
            message=message
        )
        
    except Exception as e:
        raise HTTPException(500, f"Failed to process approval: {str(e)}")

if __name__ == "__main__":
    # Development: use reload=True to auto-restart on code changes
    # Production: set reload=False and increase workers (see bash example)
    uvicorn.run("main:app",host="0.0.0.0",port=8000, log_level="info", reload=True)