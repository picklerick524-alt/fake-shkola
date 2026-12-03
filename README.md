# УчителБот: Shkolo-подобно приложение с AI помощник (Streamlit)

Табло, ученици, оценки (2–6), отсъствия, AI помощник за учителя и AI чат за GitHub репо (преглед на ученически проекти с предложение за оценка), всичко в `app.py`.
тестове, съобщения до родители и анализ на класа.

## Локално стартиране
```bash
pip install -r requirements.txt
mkdir -p .streamlit && cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # сложи ключа си
streamlit run app.py
```

## Качване в GitHub и хостинг
```bash
git init && git add . && git commit -m "УчителБот"
git branch -M main
git remote add origin https://github.com/<потребител>/uchitel-bot.git
git push -u origin main
```
След това в https://share.streamlit.io избери репото, `app.py`, и добави `ANTHROPIC_API_KEY` в Secrets.

## Важно
- Файловете `data/` и `secrets.toml` са в `.gitignore`: данните на ученици не се качват в GitHub.
- На Streamlit Cloud диск `data/` се нулира при рестарт. За реална употреба смени CSV с база данни.
- Опцията „Скрий имената“ заменя имената с „Ученик N“ преди изпращане към AI.
