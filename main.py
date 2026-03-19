import os
from fastapi import FastAPI, Request, Depends, Form, File, UploadFile
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from sqlalchemy import or_
import models, database

models.Base.metadata.create_all(bind=database.engine)
app = FastAPI()

for folder in ["static", "uploads"]:
    if not os.path.exists(folder): os.makedirs(folder)

app.mount("/static", StaticFiles(directory="static"), name="static")
app.mount("/uploads", StaticFiles(directory="uploads"), name="uploads")
templates = Jinja2Templates(directory="templates")

def get_db():
    db = database.SessionLocal()
    try: yield db
    finally: db.close()

def get_current_user(request: Request, db: Session):
    username = request.cookies.get("username")
    return db.query(models.User).filter(models.User.username == username).first() if username else None

# ГОЛОВНА ТА ВЗАЄМОДІЯ
@app.get("/")
async def home(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user: return RedirectResponse(url="/login", status_code=303)
    posts = db.query(models.Post).order_by(models.Post.id.desc()).all()
    req_count = db.query(models.Friendship).filter(models.Friendship.friend_id == user.id, models.Friendship.status == "pending").count()
    return templates.TemplateResponse("index.html", {"request": request, "posts": posts, "user": user, "req_count": req_count})

@app.post("/like/{post_id}")
async def like_post(post_id: int, db: Session = Depends(get_db), request: Request = None):
    user = get_current_user(request, db)
    if user:
        exist = db.query(models.Like).filter(models.Like.user_id == user.id, models.Like.post_id == post_id).first()
        if not exist:
            db.add(models.Like(user_id=user.id, post_id=post_id))
            db.commit()
    return RedirectResponse(url="/", status_code=303)

@app.post("/comment/{post_id}")
async def add_comment(post_id: int, content: str = Form(...), db: Session = Depends(get_db), request: Request = None):
    user = get_current_user(request, db)
    if user and content.strip():
        db.add(models.Comment(content=content, user_id=user.id, post_id=post_id))
        db.commit()
    return RedirectResponse(url="/", status_code=303)

# ПРОФІЛЬ ТА НІКНЕЙМ
@app.get("/profile/{username}")
async def profile(username: str, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    p_user = db.query(models.User).filter(models.User.username == username).first()
    if not p_user: return RedirectResponse(url="/", status_code=303)
    posts = db.query(models.Post).filter(models.Post.user_id == p_user.id).all()
    rel_status = "none"
    if user:
        if user.id == p_user.id: rel_status = "self"
        else:
            f = db.query(models.Friendship).filter(or_((models.Friendship.user_id==user.id)&(models.Friendship.friend_id==p_user.id),(models.Friendship.user_id==p_user.id)&(models.Friendship.friend_id==user.id))).first()
            if f: rel_status = f.status
    return templates.TemplateResponse("profile.html", {"request": request, "user": user, "profile_user": p_user, "posts": posts, "rel_status": rel_status})

@app.post("/update_username")
async def update_username(new_username: str = Form(...), db: Session = Depends(get_db), request: Request = None):
    user = get_current_user(request, db)
    if user:
        check = db.query(models.User).filter(models.User.username == new_username).first()
        if not check:
            user.username = new_username
            db.commit()
            res = RedirectResponse(url=f"/profile/{new_username}", status_code=303)
            res.set_cookie(key="username", value=new_username)
            return res
    return RedirectResponse(url="/", status_code=303)

@app.post("/update_avatar")
async def update_avatar(file: UploadFile = File(...), request: Request = None, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if user:
        path = f"uploads/av_{user.id}_{file.filename}"
        with open(path, "wb") as f: f.write(await file.read())
        user.avatar_url = f"/{path}"
        db.commit()
    return RedirectResponse(url=f"/profile/{user.username}", status_code=303)

# ПОШУК ТА ДРУЗІ
@app.get("/search")
async def search(request: Request, q: str = "", db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    res = db.query(models.User).filter(models.User.username.ilike(f"%{q}%"), models.User.id != user.id).all() if q else []
    return templates.TemplateResponse("search.html", {"request": request, "user": user, "results": res, "query": q})

@app.get("/friend_requests")
async def requests_v(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    incoming = db.query(models.Friendship).filter(models.Friendship.friend_id == user.id, models.Friendship.status == "pending").all()
    senders = [db.query(models.User).get(f.user_id) for f in incoming]
    return templates.TemplateResponse("requests.html", {"request": request, "user": user, "senders": senders})

@app.post("/add_friend/{f_id}")
async def add_f(f_id: int, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if user:
        db.add(models.Friendship(user_id=user.id, friend_id=f_id))
        db.commit()
    return RedirectResponse(url=f"/profile/{db.query(models.User).get(f_id).username}", status_code=303)

@app.post("/accept_friend/{s_id}")
async def accept_f(s_id: int, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    f = db.query(models.Friendship).filter(models.Friendship.user_id==s_id, models.Friendship.friend_id==user.id).first()
    if f: f.status = "accepted"; db.commit()
    return RedirectResponse(url="/friend_requests", status_code=303)

# ПОВІДОМЛЕННЯ
@app.get("/direct")
async def direct_v(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    f_ships = db.query(models.Friendship).filter(or_(models.Friendship.user_id==user.id, models.Friendship.friend_id==user.id), models.Friendship.status=="accepted").all()
    f_ids = [f.friend_id if f.user_id == user.id else f.user_id for f in f_ships]
    friends = db.query(models.User).filter(models.User.id.in_(f_ids)).all()
    return templates.TemplateResponse("direct.html", {"request": request, "user": user, "chats": friends})

@app.get("/messages/{f_id}")
async def chat_v(f_id: int, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    friend = db.query(models.User).get(f_id)
    msgs = db.query(models.Message).filter(or_((models.Message.sender_id==user.id)&(models.Message.receiver_id==f_id),(models.Message.sender_id==f_id)&(models.Message.receiver_id==user.id))).order_by(models.Message.timestamp.asc()).all()
    return templates.TemplateResponse("chat.html", {"request": request, "user": user, "friend": friend, "messages": msgs})

@app.post("/send/{f_id}")
async def send_v(f_id: int, content: str = Form(...), request: Request = None, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if user and content.strip():
        db.add(models.Message(sender_id=user.id, receiver_id=f_id, content=content))
        db.commit()
    return RedirectResponse(url=f"/messages/{f_id}", status_code=303)

# ПОСТИ ТА АВТОРИЗАЦІЯ
@app.post("/upload")
async def upload_v(caption: str = Form(...), file: UploadFile = File(...), db: Session = Depends(get_db), request: Request = None):
    user = get_current_user(request, db)
    if user:
        path = f"uploads/{file.filename}"
        with open(path, "wb") as b: b.write(await file.read())
        db.add(models.Post(image_url=f"/{path}", caption=caption, user_id=user.id))
        db.commit()
    return RedirectResponse(url="/", status_code=303)

@app.post("/register")
async def reg_v(username: str = Form(...), email: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    db.add(models.User(username=username, email=email, password=password))
    db.commit()
    res = RedirectResponse(url="/", status_code=303); res.set_cookie("username", username); return res

@app.post("/login")
async def log_v(username: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    u = db.query(models.User).filter(models.User.username==username, models.User.password==password).first()
    if u:
        res = RedirectResponse(url="/", status_code=303); res.set_cookie("username", username); return res
    return RedirectResponse(url="/login", status_code=303)

@app.get("/logout")
async def logout_v():
    res = RedirectResponse(url="/login", status_code=303); res.delete_cookie("username"); return res

@app.get("/login")
async def l_p(request: Request): return templates.TemplateResponse("login.html", {"request": request})
@app.get("/register")
async def r_p(request: Request): return templates.TemplateResponse("register.html", {"request": request})
@app.get("/upload")
async def u_p(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    return templates.TemplateResponse("upload.html", {"request": request, "user": user}) if user else RedirectResponse("/login")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)