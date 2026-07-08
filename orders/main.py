import time
from fastapi import FastAPI, Header, HTTPException, Response, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

app = FastAPI()

# Enable CORS so the grader browser client can access your API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allows all origins
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Retry-After"],
)

# -------------------------------------------------------------
# STATIC DATA & SIMULATED DATABASES (In-Memory)
# -------------------------------------------------------------
TOTAL_ORDERS = 43
RATE_LIMIT_MAX = 18
RATE_LIMIT_WINDOW = 10.0  # 10 seconds

# Mock database for catalog: IDs 1 to 43
ORDERS_DB = [{"id": i, "item": f"Product {i}"} for i in range(1, TOTAL_ORDERS + 1)]

# Storage tracking
idempotency_store = {}  # Format: { "key": {"id": "...", "data": ...} }
rate_limit_store = {}   # Format: { "client_id": [timestamp1, timestamp2, ...] }


# -------------------------------------------------------------
# 1. PER-CLIENT RATE LIMITING MIDDLEWARE / HELPER
# -------------------------------------------------------------
def check_rate_limit(client_id: str):
    if not client_id:
        return  # If no client ID header is sent, bypass or handle gracefully

    current_time = time.time()
    
    # Initialize the request history list for a new client
    if client_id not in rate_limit_store:
        rate_limit_store[client_id] = []
        
    # Clean up timestamps older than the 10-second window
    rate_limit_store[client_id] = [
        t for t in rate_limit_store[client_id] 
        if current_time - t < RATE_LIMIT_WINDOW
    ]
    
    # Check if the client has hit the maximum limit of 18 requests
    if len(rate_limit_store[client_id]) >= RATE_LIMIT_MAX:
        # Calculate how long until the oldest request falls out of the window
        oldest_request = rate_limit_store[client_id][0]
        retry_after = int(RATE_LIMIT_WINDOW - (current_time - oldest_request)) + 1
        
        raise HTTPException(
            status_code=429, 
            detail="Too Many Requests", 
            headers={"Retry-After": str(max(1, retry_after))},
        )
        
    # Record the current request timestamp
    rate_limit_store[client_id].append(current_time)


# -------------------------------------------------------------
# 2. IDEMPOTENT ORDER CREATION
# -------------------------------------------------------------
class OrderCreate(BaseModel):
    item: str = "Default Item"

@app.post("/orders", status_code=201)
def create_order(
    order_data: OrderCreate, 
    idempotency_key: str = Header(None, alias="Idempotency-Key"),
    x_client_id: str = Header(None, alias="X-Client-Id")
):
    # Enforce rate limiting first
    check_rate_limit(x_client_id)
    
    # If no idempotency key is provided, just process normally
    if not idempotency_key:
        return {"id": f"ord_no_key_{int(time.time())}", "item": order_data.item}
        
    # If the key was already used, return the EXACT same response payload saved earlier
    if idempotency_key in idempotency_store:
        return idempotency_store[idempotency_key]
        
    # Otherwise, process the fresh order creation
    new_order_id = f"ord_{idempotency_key}"
    response_payload = {"id": new_order_id, "item": order_data.item}
    
    # Save to memory map before returning
    idempotency_store[idempotency_key] = response_payload
    return response_payload


# -------------------------------------------------------------
# 3. CURSOR-BASED PAGINATION
# -------------------------------------------------------------
@app.get("/orders")
def get_orders(
    limit: int = Query(10, ge=1), 
    cursor: str = Query(None),
    x_client_id: str = Header(None, alias="X-Client-Id")
):
    # Enforce rate limiting first
    check_rate_limit(x_client_id)
    
    # Determine the starting database index based on the cursor string
    # If cursor is empty, start from index 0 (ID 1)
    start_index = 0
    if cursor:
        try:
            start_index = int(cursor)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid cursor format")

    # Slice the items based on the requested limit
    end_index = start_index + limit
    paginated_items = ORDERS_DB[start_index:end_index]
    
    # Establish the next cursor value if there are remaining items in the catalog
    next_cursor = None
    if end_index < TOTAL_ORDERS:
        next_cursor = str(end_index)
        
    return {
        "items": paginated_items,
        "next_cursor": next_cursor
    }
