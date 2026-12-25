from fastapi import FastAPI, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from datetime import datetime
from .cloud import BLOCKED_MESSAGE, firebase_project, verify_firebase_token
from .database import get_db, init_db, quota_guard, UserModel, ClothingLogModel
from .models import User, UserCreate, UserUpdate, FullReport, WeatherInfo, DustInfo, RecommendationResult
from .services.weather_service import WeatherService
from .services.recommendation_service import RecommendationService

app = FastAPI(title="Weather Cloth API")

@app.on_event("startup")
def startup_event():
    init_db()

@app.middleware("http")
async def block_when_db_full(request: Request, call_next):
    # "/"는 쿠버네티스 상태 확인용이라 막지 않는다.
    if request.url.path != "/" and await run_in_threadpool(quota_guard.blocked):
        return JSONResponse(status_code=503, content={"detail": BLOCKED_MESSAGE})
    return await call_next(request)

def current_uid(authorization: str = Header(None)):
    """Firebase 설정이 있으면 로그인한 사용자의 uid, 없으면 None."""
    if not firebase_project():
        return None
    try:
        scheme, token = (authorization or "").split(" ", 1)
        if scheme.lower() != "bearer":
            raise ValueError("no bearer token")
        return verify_firebase_token(token)
    except ValueError:
        raise HTTPException(status_code=401, detail="Login required")

def check_owner(user_id: str, uid):
    if uid is not None and uid != user_id:
        raise HTTPException(status_code=403, detail="Not your account")

@app.get("/")
def read_root():
    return {"message": "Welcome to Weather Cloth API"}

@app.post("/users/", response_model=User)
def create_user(user: UserCreate, db: Session = Depends(get_db), uid: str = Depends(current_uid)):
    check_owner(user.user_id, uid)
    db_user = db.query(UserModel).filter(UserModel.user_id == user.user_id).first()
    if db_user:
        raise HTTPException(status_code=400, detail="User already registered")
    
    new_user = UserModel(**user.dict())
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return new_user

@app.get("/users/{user_id}", response_model=User)
def get_user(user_id: str, db: Session = Depends(get_db), uid: str = Depends(current_uid)):
    check_owner(user_id, uid)
    user = db.query(UserModel).filter(UserModel.user_id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user

@app.put("/users/{user_id}", response_model=User)
def update_user(user_id: str, profile: UserUpdate, db: Session = Depends(get_db), uid: str = Depends(current_uid)):
    check_owner(user_id, uid)
    user = db.query(UserModel).filter(UserModel.user_id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    for field, value in profile.dict().items():
        setattr(user, field, value)
    db.commit()
    db.refresh(user)
    return user

@app.get("/recommend/{user_id}", response_model=FullReport)
def get_recommendation(user_id: str, db: Session = Depends(get_db), uid: str = Depends(current_uid)):
    check_owner(user_id, uid)
    user = db.query(UserModel).filter(UserModel.user_id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
        
    weather = WeatherService.get_weather(user.region)
    dust = WeatherService.get_dust(user.region)
    
    recommendation = RecommendationService.get_recommendation(
        temp=weather["feels_like"],
        humidity=weather["humidity"],
        rain=100 if weather.get("raining") else weather["rain_prob"],
        sensitivity=user.cold_sensitivity,
        heat_sensitivity=user.heat_sensitivity,
        dust_status=dust["status"],
    )
    
    return FullReport(
        user_name=user.name,
        weather=WeatherInfo(**weather),
        dust=DustInfo(**dust),
        adjusted_temp=weather["feels_like"],
        recommendation=recommendation
    )
