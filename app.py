import os
from datetime import datetime
from typing import Optional, List
from contextlib import asynccontextmanager

import asyncpg
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel


class AdCreate(BaseModel):
    title: str
    description: str
    price: float
    author: str


class AdUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    price: Optional[float] = None
    author: Optional[str] = None


class AdResponse(BaseModel):
    id: int
    title: str
    description: str
    price: float
    author: str
    created_at: datetime


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Выполняется при старте сервера
    user = os.getenv('POSTGRES_USER', 'ads_user')
    password = os.getenv('POSTGRES_PASSWORD', 'ads_password')
    database = os.getenv('POSTGRES_DB', 'ads_db')
    host = os.getenv('POSTGRES_HOST', '127.0.0.1')
    port = os.getenv('POSTGRES_PORT', '5432')

    dsn = f'postgresql://{user}:{password}@{host}:{port}/{database}'
    app.state.pool = await asyncpg.create_pool(dsn=dsn)

    async with app.state.pool.acquire() as conn:
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS advertisements (
                id SERIAL PRIMARY KEY,
                title VARCHAR(255) NOT NULL,
                description TEXT NOT NULL,
                price NUMERIC(10, 2) NOT NULL,
                author VARCHAR(100) NOT NULL,
                created_at TIMESTAMP NOT NULL
            )
        ''')
    yield

    await app.state.pool.close()


app = FastAPI(title="Доска объявлений API", lifespan=lifespan)


@app.post("/advertisement", response_model=AdResponse, status_code=201)
async def create_ad(ad: AdCreate, request: Request):
    created_at = datetime.now()
    async with request.app.state.pool.acquire() as conn:
        ad_id = await conn.fetchval(
            '''INSERT INTO advertisements (title, description, price, author, created_at)
               VALUES ($1, $2, $3, $4, $5) RETURNING id''',
            ad.title, ad.description, ad.price, ad.author, created_at
        )
        row = await conn.fetchrow('SELECT * FROM advertisements WHERE id = $1', ad_id)
    return dict(row)


@app.get("/advertisement/{advertisement_id}", response_model=AdResponse)
async def get_ad(advertisement_id: int, request: Request):
    async with request.app.state.pool.acquire() as conn:
        row = await conn.fetchrow('SELECT * FROM advertisements WHERE id = $1', advertisement_id)
    if not row:
        raise HTTPException(status_code=404, detail="Объявление не найдено")
    return dict(row)


@app.patch("/advertisement/{advertisement_id}", response_model=AdResponse)
async def update_ad(advertisement_id: int, ad: AdUpdate, request: Request):
    async with request.app.state.pool.acquire() as conn:

        row = await conn.fetchrow('SELECT id FROM advertisements WHERE id = $1', advertisement_id)
        if not row:
            raise HTTPException(
                status_code=404, detail="Объявление не найдено")

        update_data = ad.model_dump(exclude_unset=True)
        if not update_data:
            row = await conn.fetchrow('SELECT * FROM advertisements WHERE id = $1', advertisement_id)
            return dict(row)

        set_fragments = []
        values = []
        for i, (key, value) in enumerate(update_data.items(), start=1):
            set_fragments.append(f"{key} = ${i}")
            values.append(value)

        values.append(advertisement_id)
        query = f"UPDATE advertisements SET {', '.join(set_fragments)} WHERE id = ${len(values)} RETURNING *"

        updated_row = await conn.fetchrow(query, *values)
    return dict(updated_row)


@app.delete("/advertisement/{advertisement_id}")
async def delete_ad(advertisement_id: int, request: Request):
    async with request.app.state.pool.acquire() as conn:
        row = await conn.fetchrow('SELECT id FROM advertisements WHERE id = $1', advertisement_id)
        if not row:
            raise HTTPException(
                status_code=404, detail="Объявление не найдено")
        await conn.execute('DELETE FROM advertisements WHERE id = $1', advertisement_id)
    return {"status": "success"}


@app.get("/advertisement", response_model=List[AdResponse])
async def search_ads(
    request: Request,
    title: Optional[str] = None,
    author: Optional[str] = None,
    price: Optional[float] = None,
    description: Optional[str] = None,        # Добавили поле описания
    created_at: Optional[datetime] = None     # Добавили поле даты
):
    query = "SELECT * FROM advertisements WHERE 1=1"
    values = []
    param_idx = 1

    if title:
        # ILIKE для поиска без учета регистра
        query += f" AND title ILIKE ${param_idx}"
        values.append(f"%{title}%")
        param_idx += 1
    if author:
        query += f" AND author = ${param_idx}"
        values.append(author)
        param_idx += 1
    if price is not None:
        query += f" AND price = ${param_idx}"
        values.append(price)
        param_idx += 1
    if description:                               # Логика поиска по описанию
        query += f" AND description ILIKE ${param_idx}"
        values.append(f"%{description}%")
        param_idx += 1
    if created_at:                                # Логика поиска по дате
        query += f" AND created_at = ${param_idx}"
        values.append(created_at)
        param_idx += 1

    async with request.app.state.pool.acquire() as conn:
        rows = await conn.fetch(query, *values)

    return [dict(row) for row in rows]
