from pydantic import BaseModel


class WordBox(BaseModel):
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
