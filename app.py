"""УчителБот: Shkolo-подобно приложение с AI помощник за учители (Streamlit)."""
import base64
import os
import re
from datetime import date, timedelta
from pathlib import Path

import anthropic
import pandas as pd
import requests
import streamlit as st

st.set_page_config(page_title="УчителБот", page_icon="🎓", layout="wide")

MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")
DATA = Path("data")
DATA.mkdir(exist_ok=True)

# ------------------------------------------------------------------ данни
def seed():
    names = ["Иван Петров", "Мария Георгиева", "Георги Димитров", "Анна Тодорова", "Никола Иванов"]
    d0 = date.today()
    return {
        "students": pd.DataFrame({"Име": names, "Клас": ["7А"] * 5}),
        "grades": pd.DataFrame({
            "Ученик": names * 2,
            "Предмет": ["Математика"] * 5 + ["Български език"] * 5,
            "Оценка": [5.5, 6.0, 3.0, 4.5, 2.5, 5.0, 5.5, 3.5, 4.0, 3.0],
            "Тип": ["Контролно", "Контролно", "Контролно", "Контролно", "Контролно",
                    "Устно", "Устно", "Устно", "Устно", "Устно"],
            "Дата": [d0 - timedelta(days=i) for i in range(10)],
        }),
        "absences": pd.DataFrame({
            "Ученик": ["Георги Димитров", "Никола Иванов", "Никола Иванов", "Анна Тодорова"],
            "Дата": [d0 - timedelta(days=i) for i in (1, 2, 3, 5)],
            "Вид": ["Неизвинено", "Неизвинено", "Неизвинено", "Извинено"],
            "Часове": [2, 4, 3, 1],
        }),
    }

def load(name):
    p = DATA / f"{name}.csv"
    if not p.exists():
        seed()[name].to_csv(p, index=False)
    df = pd.read_csv(p)
    if "Дата" in df:
        df["Дата"] = pd.to_datetime(df["Дата"]).dt.date
    return df

def save(name, df):
    df.to_csv(DATA / f"{name}.csv", index=False)
    st.toast("Запазено ✓")

def summary(students, grades, absences):
    rows = []
    for n in students["Име"]:
        g = grades[grades["Ученик"] == n]["Оценка"]
        a = absences[absences["Ученик"] == n]
        rows.append({
            "Ученик": n,
            "Среден успех": round(g.mean(), 2) if len(g) else None,
            "Оценки": len(g),
            "Неизвинени ч.": int(a[a["Вид"] == "Неизвинено"]["Часове"].sum()),
            "Извинени ч.": int(a[a["Вид"] == "Извинено"]["Часове"].sum()),
        })
    return pd.DataFrame(rows)

students, grades, absences = load("students"), load("grades"), load("absences")
names = students["Име"].tolist()


# ------------------------------------------------------------------ GitHub
GH_TEXT = re.compile(r"\.(py|js|jsx|ts|tsx|java|c|cpp|cs|go|rs|rb|php|html|css|md|json|yml|yaml|txt|sql|sh)$", re.I)
GH_SKIP = re.compile(r"(^|/)(node_modules|dist|build|\.git|venv|\.venv|__pycache__)/")

def get_secret(name):
    try:
        return st.secrets.get(name) or os.getenv(name)
    except Exception:
        return os.getenv(name)

def parse_repo(text):
    m = re.search(r"(?:github\.com/)?([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", text.strip())
    if not m:
        raise ValueError("Невалиден адрес. Пример: streamlit/streamlit")
    return f"{m.group(1)}/{m.group(2)}"

def gh_get(path, token=None):
    h = {"Accept": "application/vnd.github+json", "User-Agent": "uchitel-bot"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    r = requests.get("https://api.github.com" + path, headers=h, timeout=20)
    if r.status_code != 200:
        raise RuntimeError(f"GitHub {r.status_code}: {r.text[:120]}")
    return r.json()

@st.cache_data(ttl=600, show_spinner="Зареждане на репото…")
def gh_load(repo, token):
    info = gh_get(f"/repos/{repo}", token)
    tree = gh_get(f"/repos/{repo}/git/trees/{info['default_branch']}?recursive=1", token)
    files = [f["path"] for f in tree["tree"]
             if f["type"] == "blob" and GH_TEXT.search(f["path"]) and not GH_SKIP.search(f["path"])
             and f.get("size", 0) < 60000][:2000]
    return {"repo": repo, "desc": info.get("description") or "", "lang": info.get("language") or "—",
            "stars": info["stargazers_count"], "branch": info["default_branch"], "files": files}

@st.cache_data(ttl=600)
def gh_file(repo, path, token):
    j = gh_get(f"/repos/{repo}/contents/{path}", token)
    return base64.b64decode(j.get("content", "")).decode("utf-8", "replace")

def gh_pick(files, question, n=8):
    words = set(re.findall(r"[a-z0-9_.-]{3,}", question.lower()))
    def score(p):
        lp = p.lower()
        sc = sum(3 for w in words if w in lp)
        sc += 2 if "readme" in lp else 0
        sc += 1 if lp.endswith(("requirements.txt", "package.json", "pyproject.toml")) else 0
        return sc
    return sorted(files, key=score, reverse=True)[:n]

GH_MODES = {
    "Въпрос": "Отговори ясно на въпроса за репото.",
    "Обясни кода": "Обясни как работи съответният код, стъпка по стъпка, разбираемо за ученик.",
    "Преглед на ученически проект": (
        "Прегледай проекта като учител: какво е направено добре, грешки, качество на кода, сигурност, "
        "и предложи оценка по скалата 2–6 с кратка обосновка и 3 конкретни съвета към ученика."),
    "Идеи за задачи": "Предложи 5 практически задачи за учениците, базирани на този код.",
}

# ------------------------------------------------------------------ навигация
st.sidebar.title("🎓 УчителБот")
page = st.sidebar.radio("Меню", ["Табло", "Ученици", "Оценки", "Отсъствия", "AI помощник", "GitHub репо"], label_visibility="collapsed")
st.sidebar.caption("Демо данни се пазят локално в папка data/.")

# ------------------------------------------------------------------ страници
if page == "Табло":
    st.header("Табло")
    s = summary(students, grades, absences)
    c1, c2, c3 = st.columns(3)
    c1.metric("Ученици", len(students))
    c2.metric("Среден успех", f"{grades['Оценка'].mean():.2f}" if len(grades) else "—")
    c3.metric("Неизвинени часове", int(s["Неизвинени ч."].sum()))
    st.subheader("Среден успех по ученици")
    st.bar_chart(s.set_index("Ученик")["Среден успех"])
    risk = s[(s["Среден успех"] < 3.5) | (s["Неизвинени ч."] >= 5)]
    st.subheader("Ученици, които се нуждаят от внимание")
    st.dataframe(risk, hide_index=True, use_container_width=True) if len(risk) else st.success("Няма ученици в риск.")

elif page == "Ученици":
    st.header("Ученици")
    edited = st.data_editor(students, num_rows="dynamic", hide_index=True, use_container_width=True)
    if st.button("Запази", type="primary"):
        save("students", edited.dropna(subset=["Име"]))
        st.rerun()

elif page == "Оценки":
    st.header("Оценки")
    subj = st.selectbox("Предмет", ["Всички"] + sorted(grades["Предмет"].dropna().unique().tolist()))
    view = grades if subj == "Всички" else grades[grades["Предмет"] == subj]
    edited = st.data_editor(
        view, num_rows="dynamic", hide_index=True, use_container_width=True,
        column_config={
            "Ученик": st.column_config.SelectboxColumn(options=names, required=True),
            "Оценка": st.column_config.NumberColumn(min_value=2.0, max_value=6.0, step=0.5, required=True),
            "Тип": st.column_config.SelectboxColumn(options=["Устно", "Контролно", "Класно", "Домашно", "Срочно"]),
            "Дата": st.column_config.DateColumn(),
        },
    )
    if st.button("Запази", type="primary"):
        rest = grades.drop(view.index) if subj != "Всички" else grades.iloc[0:0]
        save("grades", pd.concat([rest, edited], ignore_index=True))
        st.rerun()
    st.subheader("Среден успех")
    st.dataframe(grades.pivot_table(index="Ученик", columns="Предмет", values="Оценка", aggfunc="mean").round(2), use_container_width=True)

elif page == "Отсъствия":
    st.header("Отсъствия")
    edited = st.data_editor(
        absences, num_rows="dynamic", hide_index=True, use_container_width=True,
        column_config={
            "Ученик": st.column_config.SelectboxColumn(options=names, required=True),
            "Вид": st.column_config.SelectboxColumn(options=["Извинено", "Неизвинено"], required=True),
            "Часове": st.column_config.NumberColumn(min_value=1, max_value=8, step=1),
            "Дата": st.column_config.DateColumn(),
        },
    )
    if st.button("Запази", type="primary"):
        save("absences", edited)
        st.rerun()

elif page == "GitHub репо":
    st.header("AI чат за GitHub репо")
    key = get_secret("ANTHROPIC_API_KEY")
    if not key:
        st.error("Липсва ANTHROPIC_API_KEY. Добави го в .streamlit/secrets.toml или като променлива на средата.")
        st.stop()
    token = get_secret("GITHUB_TOKEN")

    c1, c2 = st.columns([3, 1])
    url = c1.text_input("GitHub репо", placeholder="напр. streamlit/streamlit или https://github.com/user/projekt")
    c2.write("")
    if c2.button("Зареди", type="primary", use_container_width=True):
        try:
            st.session_state.gh = gh_load(parse_repo(url), token)
            st.session_state.gh_chat = []
        except Exception as e:
            st.error(str(e))

    gh = st.session_state.get("gh")
    if not gh:
        st.info("Въведи репо, за да започнеш разговор (напр. ученически проект).")
        st.stop()

    st.caption(f"**{gh['repo']}** · {gh['lang']} · ★ {gh['stars']} · {len(gh['files'])} файла · {gh['desc']}")
    mode = st.selectbox("Режим", list(GH_MODES))
    with st.expander("Файлове в репото"):
        st.write("\n".join(f"- `{f}`" for f in gh["files"][:200]))

    for m in st.session_state.setdefault("gh_chat", []):
        st.chat_message(m["role"]).write(m["content"])

    q = st.chat_input("Попитай за кода…")
    if q:
        st.session_state.gh_chat.append({"role": "user", "content": q})
        st.chat_message("user").write(q)
        picked = gh_pick(gh["files"], q)
        parts = []
        for f in picked:
            try:
                parts.append(f"### {f}\n```\n{gh_file(gh['repo'], f, token)[:12000]}\n```")
            except Exception:
                pass
        system = (
            f"Ти си AI помощник на учител по информатика. Репо: {gh['repo']} ({gh['desc'] or 'без описание'}).\n"
            f"{GH_MODES[mode]}\nОтговаряй на български и посочвай пътя на файловете. "
            "Ако нещо го няма в контекста, кажи го, не гадай.\n\nСтруктура:\n"
            + "\n".join(gh["files"][:400]) + "\n\nРелевантни файлове:\n" + "\n\n".join(parts)
        )
        with st.chat_message("assistant"):
            box, text = st.empty(), ""
            try:
                with anthropic.Anthropic(api_key=key).messages.stream(
                        model=MODEL, max_tokens=2000, system=system,
                        messages=st.session_state.gh_chat) as stream:
                    for chunk in stream.text_stream:
                        text += chunk
                        box.write(text)
            except Exception as e:
                text = f"Грешка: {e}"
                box.error(text)
            st.caption("Използвани файлове: " + ", ".join(f"`{f}`" for f in picked))
        st.session_state.gh_chat.append({"role": "assistant", "content": text})

    with st.expander("Запиши оценка за проекта"):
        who = st.selectbox("Ученик", names)
        subj = st.text_input("Предмет", "Информационни технологии")
        grade = st.number_input("Оценка", 2.0, 6.0, 5.0, 0.5)
        if st.button("Добави в Оценки"):
            row = pd.DataFrame([{"Ученик": who, "Предмет": subj, "Оценка": grade, "Тип": "Домашно", "Дата": date.today()}])
            save("grades", pd.concat([grades, row], ignore_index=True))

else:  # AI помощник
    st.header("AI помощник за учители")
    key = st.secrets.get("ANTHROPIC_API_KEY", None) if hasattr(st, "secrets") else None
    key = key or os.getenv("ANTHROPIC_API_KEY")
    if not key:
        st.error("Липсва ANTHROPIC_API_KEY. Добави го в .streamlit/secrets.toml или като променлива на средата.")
        st.stop()

    anon = st.toggle("Скрий имената на учениците от AI (препоръчително)", value=True,
                     help="Имената се заменят с „Ученик 1, 2…“ преди изпращане и се връщат в отговора.")
    alias = {n: f"Ученик {i + 1}" for i, n in enumerate(names)}

    def hide(t):
        for n, a in alias.items():
            t = t.replace(n, a)
        return t

    def show(t):
        for n, a in sorted(alias.items(), key=lambda x: -len(x[1])):
            t = t.replace(a, n)
        return t

    s = summary(students, grades, absences)
    ctx = s.to_csv(index=False)
    system = (
        "Ти си AI помощник на учител в българско училище, подобен по задачи на платформата Шкоуло. "
        "Помагаш с планове на уроци, тестове, обратна връзка за ученици, съобщения до родители и анализ на успеха. "
        "Пиши на български, ясно и професионално; оценяването е по скалата 2–6. "
        "Не измисляй данни за ученици, използвай само дадените.\n\nДанни за класа (CSV):\n"
        + (hide(ctx) if anon else ctx)
    )

    if "chat" not in st.session_state:
        st.session_state.chat = []

    cols = st.columns(5)
    quick = {
        "План на урок": "Направи план на 45-минутен урок по тема: ",
        "Тест": "Съставѝ тест с 10 въпроса по тема: ",
        "Съобщение до родители": "Напиши учтиво съобщение до родителите на ",
        "Анализ на класа": "Анализирай успеха и отсъствията в класа и дай конкретни препоръки.",
        "Обратна връзка": "Напиши персонална обратна връзка за ученика ",
    }
    for col, (label, text) in zip(cols, quick.items()):
        if col.button(label, use_container_width=True):
            if text.endswith(" "):
                st.session_state.draft = text
            else:
                st.session_state.pending = text
    if st.session_state.get("draft"):
        st.info(f"Допиши в полето по-долу: „{st.session_state.pop('draft')}…“")

    for m in st.session_state.chat:
        st.chat_message(m["role"]).write(m["content"])

    prompt = st.chat_input("Попитай нещо…") or st.session_state.pop("pending", None)
    if prompt:
        st.session_state.chat.append({"role": "user", "content": prompt})
        st.chat_message("user").write(prompt)
        msgs = [{"role": m["role"], "content": hide(m["content"]) if anon else m["content"]}
                for m in st.session_state.chat]
        with st.chat_message("assistant"):
            box, text = st.empty(), ""
            try:
                client = anthropic.Anthropic(api_key=key)
                with client.messages.stream(model=MODEL, max_tokens=2000, system=system, messages=msgs) as stream:
                    for chunk in stream.text_stream:
                        text += chunk
                        box.write(show(text) if anon else text)
            except Exception as e:
                text = f"Грешка: {e}"
                box.error(text)
        st.session_state.chat.append({"role": "assistant", "content": show(text) if anon else text})

    if st.session_state.chat and st.button("Изчисти чата"):
        st.session_state.chat = []
        st.rerun()
