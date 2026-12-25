from typing import List, Optional
from pydantic import BaseModel, Field
from datetime import datetime

class ProfileBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    region: str = Field("서울", min_length=1, max_length=50)
    cold_sensitivity: int = Field(3, ge=1, le=5)
    heat_sensitivity: int = Field(3, ge=1, le=5)

class UserBase(ProfileBase):
    user_id: str = Field(..., min_length=1, max_length=50)

class UserCreate(UserBase):
    pass

class UserUpdate(ProfileBase):
    pass

class User(UserBase):
    created_at: datetime
    updated_at: datetime

    class Config:
        orm_mode = True

class WeatherInfo(BaseModel):
    temperature: float
    feels_like: float
    humidity: int
    rain_prob: int
    wind_speed: float
    description: str
    source: str  # "기상청" 또는 "시연값"
    observed_at: str = ""

class DustInfo(BaseModel):
    pm10: Optional[int]  # 측정소가 모두 점검 중이면 없다
    pm25: Optional[int]
    status: str
    source: str  # "에어코리아" 또는 "시연값"
    observed_at: str = ""

class RecommendationResult(BaseModel):
    outer: Optional[str]
    top: str
    bottom: str
    shoes: str
    accessories: List[str]
    warmth_score: float
    tips: List[str]

class FullReport(BaseModel):
    user_name: str
    weather: WeatherInfo
    dust: DustInfo
    adjusted_temp: float
    recommendation: RecommendationResult
    timestamp: datetime = Field(default_factory=datetime.now)
