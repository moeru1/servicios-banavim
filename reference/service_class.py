"""
Service data class for in-memory operations (not tied to SQLModel)
"""
from dataclasses import dataclass
from typing import Optional
from datetime import date, time


@dataclass
class ServiceData:
    """Data class to represent a service provided to a victim."""
    subservice: str
    date: Optional[str] = None
    time: Optional[str] = None
    service_type: str = ""
    case_id_str: str = ""  # The EUV-# identifier string
    detail_url: Optional[str] = None
