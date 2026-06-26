from sqlalchemy import Column, Integer, String, DateTime, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
from datetime import datetime, timezone

Base = declarative_base()


class Victim(Base):
    __tablename__ = "victims"

    id = Column(Integer, primary_key=True)
    euv = Column(String, unique=True, index=True)
    nombre = Column(String)
    apellido_paterno = Column(String)
    apellido_materno = Column(String)
    fecha_nacimiento = Column(String)
    ultimo_hecho = Column(String)
    curp = Column(String)
    looked_up_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<Victim(euv='{self.euv}', nombre='{self.nombre}')>"


def init_db(db_path="sqlite:///banavim.db"):
    engine = create_engine(db_path, echo=False)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    return engine, Session()
