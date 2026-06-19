"""
SQLAlchemy database models for BANAVIM data
"""
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Date, Time, create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship, sessionmaker
import datetime

Base = declarative_base()


class Victim(Base):
    """Represents a victim in the BANAVIM system"""
    __tablename__ = 'victims'
    
    id = Column(Integer, primary_key=True)
    euv = Column(String, unique=True, index=True)
    name = Column(String)
    curp = Column(String, index=True)
    sex = Column(String)
    nationality = Column(String)
    entity = Column(String)
    birth_date = Column(Date, nullable=True)
    
    # Define relationships
    cases = relationship("ViolenceCase", back_populates="victim", cascade="all, delete-orphan")
    
    def __repr__(self):
        return f"<Victim(euv='{self.euv}', name='{self.name}')>"


class ViolenceCase(Base):
    """Represents a violence case in the BANAVIM system"""
    __tablename__ = 'violence_cases'
    
    id = Column(Integer, primary_key=True)
    case_id = Column(String, unique=True, index=True)  # The EUV-# identifier
    victim_id = Column(Integer, ForeignKey('victims.id'))
    date = Column(Date, nullable=True)
    violence_modality = Column(String)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)
    
    # Define relationships
    victim = relationship("Victim", back_populates="cases")
    services = relationship("Service", back_populates="case", cascade="all, delete-orphan")
    aggressors = relationship("Aggressor", back_populates="case", cascade="all, delete-orphan")
    
    def __repr__(self):
        return f"<ViolenceCase(case_id='{self.case_id}')>"


class Service(Base):
    """Represents a service provided to a victim in the BANAVIM system"""
    __tablename__ = 'services'
    
    id = Column(Integer, primary_key=True)
    case_id = Column(Integer, ForeignKey('violence_cases.id'))
    subservice = Column(String)
    date = Column(Date, nullable=True)
    time = Column(Time, nullable=True)
    service_type = Column(String)
    detail_url = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    
    # Define relationships
    case = relationship("ViolenceCase", back_populates="services")
    
    def __repr__(self):
        return f"<Service(subservice='{self.subservice}', date='{self.date}')>"


class Aggressor(Base):
    """Represents an aggressor in the BANAVIM system"""
    __tablename__ = 'aggressors'
    
    id = Column(Integer, primary_key=True)
    case_id = Column(Integer, ForeignKey('violence_cases.id'))
    name = Column(String)
    age = Column(Integer, nullable=True)
    relationship_ = Column(String)
    detail_url = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    
    # Define relationships
    case = relationship("ViolenceCase", back_populates="aggressors")
    
    def __repr__(self):
        return f"<Aggressor(name='{self.name}', relationship='{self.relationship_}')>"


def init_db(db_path='sqlite:///banavim.db'):
    """Initialize the database and return the engine and session"""
    engine = create_engine(db_path, echo=False)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    return engine, session
