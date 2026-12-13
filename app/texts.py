"""Тексты интерфейса бота на русском, казахском и английском.
Казахские формулировки стоит вычитать носителю языка из команды."""

TEXTS = {
    "choose_lang": {
        "ru": "Выберите язык / Тілді таңдаңыз / Choose a language:",
        "kk": "Выберите язык / Тілді таңдаңыз / Choose a language:",
    },
    "welcome": {
        "ru": ("<b>ИИ-тренер к сессии</b>\n\n"
               "Я помогу подготовиться к экзамену по материалам вашего курса:\n"
               "1. /new — добавьте предмет и дату экзамена\n"
               "2. Отправьте лекции и силлабус (PDF, DOCX, PPTX или фото)\n"
               "3. Я выделю темы и составлю план по дням\n"
               "4. Каждый день — темы дня и тест с разбором ошибок\n\n"
               "Если экзамен — устный зачёт, ИИ задаёт открытые вопросы: отвечайте текстом или голосовым.\n\n"
               "Команды: /today — темы дня, /test — тест, /more — пройти ещё, /format — формат экзамена, "
               "/plan — план, /progress — прогресс, "
               "/review — повторить слабые темы, /final — итоговый тест, /subjects — предметы, "
               "/edit — переименовать, изменить дату или удалить предмет, "
               "/web — открыть веб-приложение, /lang — язык\n\n"
               "<b>Викторины для Quizizz:</b> /quiz — ИИ составит вопросы по выбранным темам, "
               "/import — добавить свои готовые вопросы, /quizzes — последняя викторина"),
        "kk": ("<b>Сессияға дайындық ЖИ-жаттықтырушысы</b>\n\n"
               "Курсыңыздың материалдары бойынша емтиханға дайындалуға көмектесемін:\n"
               "1. /new — пәнді және емтихан күнін қосыңыз\n"
               "2. Дәрістер мен силлабусты жіберіңіз (PDF, DOCX, PPTX немесе фото)\n"
               "3. Мен тақырыптарды бөліп, күндер бойынша жоспар құрамын\n"
               "4. Күн сайын — күн тақырыптары және қателерді талдайтын тест\n\n"
               "Емтихан ауызша сынақ болса, ЖИ ашық сұрақтар қояды: мәтінмен немесе дауыстық хабарламамен жауап беріңіз.\n\n"
               "Командалар: /today — күн тақырыптары, /test — тест, /more — тағы өту, /format — емтихан форматы, "
               "/plan — жоспар, /progress — үлгерім, "
               "/review — әлсіз тақырыптарды қайталау, /final — қорытынды тест, /subjects — пәндер, "
               "/edit — пәннің атауын, күнін өзгерту немесе жою, "
               "/web — веб-қосымшаны ашу, /lang — тіл\n\n"
               "<b>Quizizz викториналары:</b> /quiz — ЖИ таңдалған тақырыптар бойынша сұрақ құрастырады, "
               "/import — өз дайын сұрақтарыңызды қосу, /quizzes — соңғы викторина"),
    },
    "ask_title": {"ru": "Как называется предмет?", "kk": "Пәннің атауы қандай?"},
    "ask_date": {"ru": "Когда экзамен? Напишите дату в формате ДД.ММ.ГГГГ, например 25.12.2026",
                 "kk": "Емтихан қашан? Күнді КК.АА.ЖЖЖЖ форматында жазыңыз, мысалы 25.12.2026"},
    "bad_date": {"ru": "Не понял дату. Напишите в формате ДД.ММ.ГГГГ, например 25.12.2026",
                 "kk": "Күнді түсінбедім. КК.АА.ЖЖЖЖ форматында жазыңыз, мысалы 25.12.2026"},
    "subject_created": {"ru": "Предмет «{title}» добавлен, экзамен {date}.\n\nТеперь отправьте лекции и силлабус: "
                              "файлами PDF, DOCX, PPTX или фото конспекта. Можно несколько файлов по очереди.",
                        "kk": "«{title}» пәні қосылды, емтихан {date}.\n\nЕнді дәрістер мен силлабусты жіберіңіз: "
                              "PDF, DOCX, PPTX файлдары немесе конспект фотосы. Бірнеше файлды кезекпен жіберуге болады."},
    "no_subject": {"ru": "Сначала добавьте предмет командой /new", "kk": "Алдымен /new командасымен пән қосыңыз"},
    "processing": {"ru": "📖 «{file}»: читаю материал и выделяю темы… Это займёт до минуты.",
                   "kk": "📖 «{file}»: материалды оқып, тақырыптарды бөліп жатырмын… Бұл бір минутқа дейін созылады."},
    "processing_step": {"ru": "📖 «{file}»: {step}…", "kk": "📖 «{file}»: {step}…"},
    "queued": {"ru": "⏳ «{file}»: в очереди, обработаю после предыдущих файлов.",
               "kk": "⏳ «{file}»: кезекте, алдыңғы файлдардан кейін өңдеймін."},
    "too_big": {"ru": "«{file}» больше 20 МБ — Telegram не даёт ботам скачивать такие файлы. "
                      "Разделите файл или загрузите его через веб-приложение (/web).",
                "kk": "«{file}» 20 МБ-тан үлкен — Telegram боттарға мұндай файлдарды жүктеуге рұқсат бермейді. "
                      "Файлды бөліңіз немесе веб-қосымша арқылы жүктеңіз (/web)."},
    "download_failed": {"ru": "«{file}»: Telegram не успел передать файл. Отправьте его ещё раз.",
                        "kk": "«{file}»: Telegram файлды уақытында жібере алмады. Қайта жіберіңіз."},
    "quiz_failed": {"ru": "Не удалось составить тест. Попробуйте ещё раз через минуту.",
                    "kk": "Тест құрастыру мүмкін болмады. Бір минуттан кейін қайталап көріңіз."},
    "upload_failed": {"ru": "«{file}»: не удалось обработать файл. Отправьте его ещё раз чуть позже.",
                      "kk": "«{file}»: файлды өңдеу мүмкін болмады. Сәл кейінірек қайта жіберіңіз."},
    "topics_found": {"ru": "Из «{file}» выделено тем: {n}", "kk": "«{file}» ішінен бөлінген тақырыптар: {n}"},
    "btn_plan": {"ru": "Составить план", "kk": "Жоспар құру"},
    "btn_test": {"ru": "Тест на сегодня", "kk": "Бүгінгі тест"},
    "btn_review": {"ru": "Повторить слабые темы", "kk": "Әлсіз тақырыптарды қайталау"},
    "btn_web": {"ru": "Открыть веб-приложение", "kk": "Веб-қосымшаны ашу"},
    "more_files": {"ru": "Можно отправить ещё файлы или составить план.",
                   "kk": "Тағы файл жіберуге немесе жоспар құруға болады."},
    "plan_title": {"ru": "<b>План подготовки: {title}</b>\nЭкзамен {date}, осталось дней: {days}",
                   "kk": "<b>Дайындық жоспары: {title}</b>\nЕмтихан {date}, қалған күн: {days}"},
    "plan_final": {"ru": "итоговый пробный тест", "kk": "қорытынды сынақ тест"},
    "plan_review": {"ru": "повторить", "kk": "қайталау"},
    "plan_more": {"ru": "…и ещё дней: {n}. Весь план — в веб-приложении (/web).",
                  "kk": "…тағы {n} күн. Толық жоспар — веб-қосымшада (/web)."},
    "no_plan": {"ru": "План ещё не составлен. Загрузите материалы и нажмите «Составить план».",
                "kk": "Жоспар әлі құрылмаған. Материалдарды жүктеп, «Жоспар құру» батырмасын басыңыз."},
    "today_title": {"ru": "<b>Темы на сегодня — {title}</b>", "kk": "<b>Бүгінгі тақырыптар — {title}</b>"},
    "today_none": {"ru": "На сегодня в плане ничего нет.", "kk": "Бүгінге жоспарда ештеңе жоқ."},
    "today_final": {"ru": "Сегодня итоговый пробный тест по всему курсу. Нажмите /test",
                    "kk": "Бүгін бүкіл курс бойынша қорытынды сынақ тест. /test басыңыз"},
    "generating": {"ru": "Составляю вопросы по вашим лекциям…", "kk": "Дәрістеріңіз бойынша сұрақтар құрастырып жатырмын…"},
    "question": {"ru": "<b>Вопрос {i} из {n}</b>\n\n{text}", "kk": "<b>{n} сұрақтың {i}-сі</b>\n\n{text}"},
    "right": {"ru": "✅ Верно!", "kk": "✅ Дұрыс!"},
    "wrong": {"ru": "❌ Неверно. Правильный ответ: {answer}", "kk": "❌ Қате. Дұрыс жауап: {answer}"},
    "source": {"ru": "Источник: {src}", "kk": "Дереккөз: {src}"},
    "result": {"ru": "<b>Результат: {c} из {t}</b>", "kk": "<b>Нәтиже: {t} сұрақтың {c}-і дұрыс</b>"},
    "weak_list": {"ru": "Слабые темы — поставил на повторение завтра:", "kk": "Әлсіз тақырыптар — ертең қайталауға қойдым:"},
    "all_good": {"ru": "Слабых тем нет, отличная работа!", "kk": "Әлсіз тақырып жоқ, керемет!"},
    "progress_title": {"ru": "<b>Готовность к экзамену «{title}»: {r}%</b>",
                       "kk": "<b>«{title}» емтиханына дайындық: {r}%</b>"},
    "legend": {"ru": "🟢 выучено  🟡 почти  🔴 слабая  ⚪ не проверяли",
               "kk": "🟢 меңгерілді  🟡 жақсы  🔴 әлсіз  ⚪ тексерілмеген"},
    "web_link": {"ru": "Ссылка для входа в веб-приложение (действует 15 минут):\n{url}",
                 "kk": "Веб-қосымшаға кіру сілтемесі (15 минут жарамды):\n{url}"},
    "subjects_title": {"ru": "Ваши предметы (нажмите, чтобы выбрать):", "kk": "Пәндеріңіз (таңдау үшін басыңыз):"},
    "subjects_none": {"ru": "Предметов пока нет. Добавьте командой /new", "kk": "Әзірге пән жоқ. /new командасымен қосыңыз"},
    "subject_selected": {"ru": "Текущий предмет: {title}", "kk": "Ағымдағы пән: {title}"},
    "reminder": {"ru": "📚 <b>{title}</b>: темы на сегодня", "kk": "📚 <b>{title}</b>: бүгінгі тақырыптар"},
    "error": {"ru": "⚠️ {msg}", "kk": "⚠️ {msg}"},
    # ---- Викторины для Quizizz ----
    "vic_pick": {"ru": "<b>Викторина для Quizizz — {title}</b>\nОтметьте темы, по которым ИИ составит вопросы, и нажмите «Дальше».",
                 "kk": "<b>Quizizz викторинасы — {title}</b>\nЖИ сұрақ құрастыратын тақырыптарды белгілеп, «Әрі қарай» басыңыз."},
    "vic_no_topics": {"ru": "В предмете ещё нет тем. Сначала отправьте лекции файлами.",
                      "kk": "Пәнде әлі тақырып жоқ. Алдымен дәрістерді файлмен жіберіңіз."},
    "vic_all": {"ru": "Выбрать все", "kk": "Барлығын таңдау"},
    "vic_none": {"ru": "Сбросить", "kk": "Тазалау"},
    "vic_next": {"ru": "Дальше ➡", "kk": "Әрі қарай ➡"},
    "vic_pick_one": {"ru": "Выберите хотя бы одну тему", "kk": "Кем дегенде бір тақырып таңдаңыз"},
    "vic_count": {"ru": "Выбрано тем: {n}. Сколько вопросов составить? (до {max}, своё число — кнопкой ниже)", "kk": "Таңдалған тақырып: {n}. Қанша сұрақ құрастыру керек? ({max}-ге дейін, өз саныңызды төмендегі батырмамен)"},
    "vic_generating": {"ru": "ИИ составляет {n} вопросов по выбранным темам… Большие викторины — до минуты.", "kk": "ЖИ таңдалған тақырыптар бойынша {n} сұрақ құрастыруда… Үлкен викторина — бір минутқа дейін."},
    "vic_list": {"ru": "<b>{title}</b>\nВопросов: {total}, в викторине: {inc}. ✅ — войдёт в Quizizz, ⬜ — нет.",
                 "kk": "<b>{title}</b>\nСұрақтар: {total}, викторинада: {inc}. ✅ — Quizizz-ке кіреді, ⬜ — кірмейді."},
    "vic_buttons": {"ru": "Нажмите на вопрос, чтобы включить или исключить его:",
                    "kk": "Сұрақты қосу немесе алып тастау үшін басыңыз:"},
    "vic_on": {"ru": "Включить все", "kk": "Барлығын қосу"},
    "vic_off": {"ru": "Исключить все", "kk": "Барлығын алып тастау"},
    "vic_add": {"ru": "➕ Добавить свои вопросы", "kk": "➕ Өз сұрақтарыңызды қосу"},
    "vic_more": {"ru": "🤖 Ещё вопросы от ИИ", "kk": "🤖 ЖИ-ден тағы сұрақтар"},
    "vic_export": {"ru": "📥 Файл для Quizizz", "kk": "📥 Quizizz файлы"},
    "vic_too_many": {"ru": "Кнопками показаны первые {n} вопросов.", "kk": "Батырмалармен алғашқы {n} сұрақ көрсетілген."},
    "vic_none_yet": {"ru": "Викторин пока нет. Создайте командой /quiz или /import",
                     "kk": "Әзірге викторина жоқ. /quiz немесе /import командасымен жасаңыз"},
    "imp_prompt": {"ru": ("Отправьте готовые вопросы с ответами — текстом, файлом (TXT, DOCX, PDF, XLSX, CSV) "
                          "или фото (можно несколько страниц одним альбомом). "
                          "ИИ распознает любой понятный формат, например:\n\n"
                          "<code>1. Что такое инфляция?\nA) Рост общего уровня цен *\nB) Снижение цен\nC) Рост зарплат\n\n"
                          "2. Кто повышает базовую ставку?\nA) Правительство\nB) Национальный банк\nОтвет: B</code>\n\n"
                          "Правильный вариант отметьте звёздочкой *, плюсом + или строкой «Ответ: …». "
                          "Вопросы добавятся в викторину «{title}». /cancel — отмена."),
                   "kk": ("Дайын сұрақтарды жауаптарымен жіберіңіз — мәтінмен, файлмен (TXT, DOCX, PDF, XLSX, CSV) "
                          "немесе фотомен (бірнеше бетті бір альбоммен жіберуге болады). "
                          "ЖИ кез келген түсінікті форматты таниды, мысалы:\n\n"
                          "<code>1. Инфляция дегеніміз не?\nA) Бағаның жалпы деңгейінің өсуі *\nB) Бағаның төмендеуі\n\n"
                          "2. Базалық мөлшерлемені кім көтереді?\nA) Үкімет\nB) Ұлттық банк\nЖауап: B</code>\n\n"
                          "Дұрыс нұсқаны жұлдызшамен *, плюспен + немесе «Жауап: …» жолымен белгілеңіз. "
                          "Сұрақтар «{title}» викторинасына қосылады. /cancel — болдырмау.")},
    "imp_questions": {"ru": "вопросы", "kk": "сұрақтар"},
    "imp_reading": {"ru": "Распознаю вопросы…", "kk": "Сұрақтарды танып жатырмын…"},
    "imp_done": {"ru": "Добавлено вопросов: {n}", "kk": "Қосылған сұрақтар: {n}"},
    "cancelled": {"ru": "Отменено.", "kk": "Болдырылмады."},
    "export_caption": {"ru": ("Викторина «{title}», вопросов: {n}.\n\n<b>Как загрузить в Quizizz (Wayground):</b>\n"
                              "1. Войдите на wayground.com (бывший quizizz.com) как учитель.\n"
                              "2. «Создать» → «Тест / Assessment».\n"
                              "3. «Импорт» → «Таблица / Spreadsheet» → загрузите этот файл.\n"
                              "4. Проверьте вопросы и нажмите «Продолжить», затем «Опубликовать».\n\n"
                              "Правильный ответ — в столбце Correct Answer (номер варианта), время — 30 с на вопрос."),
                       "kk": ("«{title}» викторинасы, сұрақтар: {n}.\n\n<b>Quizizz-ке (Wayground) жүктеу:</b>\n"
                              "1. wayground.com сайтына (бұрынғы quizizz.com) мұғалім ретінде кіріңіз.\n"
                              "2. «Жасау» → «Тест / Assessment».\n"
                              "3. «Импорт» → «Кесте / Spreadsheet» → осы файлды жүктеңіз.\n"
                              "4. Сұрақтарды тексеріп, «Жалғастыру», содан кейін «Жариялау» басыңыз.\n\n"
                              "Дұрыс жауап — Correct Answer бағанында (нұсқа нөмірі), уақыт — әр сұраққа 30 с.")},
    # ---- Формат экзамена и устный зачёт ----
    "date_past": {"ru": "Дата экзамена должна быть в будущем.", "kk": "Емтихан күні болашақта болуы керек."},
    "ask_format": {"ru": "Какой формат экзамена?\n\n<b>Тест</b> — вопросы с вариантами ответа.\n"
                         "<b>Устный зачёт</b> — открытые вопросы: отвечаете своими словами текстом или голосовым, "
                         "ИИ сверяет ответ с лекцией и ставит оценку.",
                   "kk": "Емтихан форматы қандай?\n\n<b>Тест</b> — жауап нұсқалары бар сұрақтар.\n"
                         "<b>Ауызша сынақ</b> — ашық сұрақтар: өз сөзіңізбен мәтінмен немесе дауыстық хабарламамен "
                         "жауап бересіз, ЖИ жауапты дәріспен салыстырып бағалайды."},
    "fmt_test": {"ru": "📝 Тест", "kk": "📝 Тест"},
    "fmt_oral": {"ru": "🎤 Устный зачёт", "kk": "🎤 Ауызша сынақ"},
    "format_is": {"ru": "Формат экзамена: {fmt}. Изменить — /format", "kk": "Емтихан форматы: {fmt}. Өзгерту — /format"},
    "format_current": {"ru": "«{title}»: сейчас {fmt}. Выберите формат:",
                       "kk": "«{title}»: қазір {fmt}. Форматты таңдаңыз:"},
    "kind_daily": {"ru": "Тест на сегодня", "kk": "Бүгінгі тест"},
    "kind_extra": {"ru": "Ещё тест (новые вопросы)", "kk": "Тағы тест (жаңа сұрақтар)"},
    "kind_review": {"ru": "Повторение слабых тем", "kk": "Әлсіз тақырыптарды қайталау"},
    "kind_final": {"ru": "Итоговый тест", "kk": "Қорытынды тест"},
    "fewer_q": {"ru": "По вашим лекциям получилось {got} разных вопросов из {n}. Загрузите ещё материалы, чтобы вопросов было больше.", "kk": "Дәрістеріңіз бойынша {n} сұрақтың {got} әртүрлісі ғана шықты. Сұрақ көбірек болуы үшін тағы материал жүктеңіз."},
    "btn_custom_n": {"ru": "✏️ Своё число", "kk": "✏️ Өз санымды"},
    "ask_custom_n": {"ru": "Напишите число вопросов от {min} до {max}:", "kk": "Сұрақ санын жазыңыз ({min}–{max}):"},
    "bad_custom_n": {"ru": "Нужно целое число от {min} до {max}. Попробуйте ещё раз:", "kk": "{min}-ден {max}-ге дейінгі бүтін сан керек. Қайта жазыңыз:"},
    "count_test": {"ru": "<b>{kind}</b>\nСколько вопросов? (обычно {d}, можно до {max} — кнопка «Своё число»)",
                   "kk": "<b>{kind}</b>\nҚанша сұрақ? (әдетте {d}, {max}-ге дейін — «Өз санымды» батырмасы)"},
    "count_oral": {"ru": "<b>{kind}</b> — устный зачёт\nСколько вопросов? (обычно {d}, можно до {max} — кнопка «Своё число»)\n"
                         "На каждый отвечайте текстом или голосовым сообщением.",
                   "kk": "<b>{kind}</b> — ауызша сынақ\nҚанша сұрақ? (әдетте {d}, {max}-ге дейін — «Өз санымды» батырмасы)\n"
                         "Әрқайсысына мәтінмен немесе дауыстық хабарламамен жауап беріңіз."},
    "open_hint": {"ru": "✍️ Напишите ответ или 🎤 отправьте голосовое сообщение.",
                  "kk": "✍️ Жауапты жазыңыз немесе 🎤 дауыстық хабарлама жіберіңіз."},
    "open_checking": {"ru": "Проверяю ответ по лекции…", "kk": "Жауапты дәріс бойынша тексеріп жатырмын…"},
    "open_checking_voice": {"ru": "Расшифровываю голосовое и проверяю ответ…",
                            "kk": "Дауыстық хабарламаны мәтінге айналдырып, жауапты тексеріп жатырмын…"},
    "open_transcript": {"ru": "🗣 <i>Ваш ответ:</i> {text}", "kk": "🗣 <i>Сіздің жауабыңыз:</i> {text}"},
    "open_saving": {"ru": "Сохраняю ответ…", "kk": "Жауапты сақтап жатырмын…"},
    "open_saved": {"ru": "✅ Ответ принят. Оценки и эталонные ответы — в конце теста.",
                   "kk": "✅ Жауап қабылданды. Бағалар мен үлгі жауаптар — тест соңында."},
    "open_voice_check": {"ru": "✅ Ответ сохранён. Проверьте расшифровку: если голос распознан неверно, "
                               "отправьте голосовое или текст ещё раз — засчитается последний вариант.",
                         "kk": "✅ Жауап сақталды. Мәтінді тексеріңіз: дауыс қате танылса, дауыстық хабарламаны немесе "
                               "мәтінді қайта жіберіңіз — соңғы нұсқасы есептеледі."},
    "btn_next": {"ru": "Дальше ➡️", "kk": "Әрі қарай ➡️"},
    "grading": {"ru": "ИИ проверяет все ваши ответы…", "kk": "ЖИ барлық жауаптарыңызды тексеріп жатыр…"},
    "btn_finish_retry": {"ru": "🔁 Проверить ещё раз", "kk": "🔁 Қайта тексеру"},
    "open_review_title": {"ru": "<b>Разбор ответов</b>", "kk": "<b>Жауаптарды талдау</b>"},
    "open_score": {"ru": "Оценка: {p}%", "kk": "Баға: {p}%"},
    "open_reference": {"ru": "<b>Эталонный ответ:</b> {text}", "kk": "<b>Үлгі жауап:</b> {text}"},
    "voice_too_long": {"ru": "Голосовое длиннее 5 минут — ответьте короче.",
                       "kk": "Дауыстық хабарлама 5 минуттан ұзақ — қысқарақ жауап беріңіз."},
    "voice_failed": {"ru": "Не удалось обработать ответ. Отправьте его ещё раз.",
                     "kk": "Жауапты өңдеу мүмкін болмады. Қайта жіберіңіз."},
    "result_open": {"ru": "За каждый ответ — балл от 0 до 1 по оценке ИИ. Итог: {p}%",
                    "kk": "Әр жауапқа ЖИ бағасы бойынша 0-ден 1-ге дейін балл. Қорытынды: {p}%"},
    "btn_format": {"ru": "⚙️ Формат экзамена: тест / устный", "kk": "⚙️ Емтихан форматы: тест / ауызша"},
    "btn_more": {"ru": "🔁 Пройти ещё", "kk": "🔁 Тағы өту"},
    # ---------- Редактирование предметов ----------
    "subject_card": {"ru": "<b>{title}</b>\nЭкзамен: {date} (осталось дней: {days})\nФормат: {fmt}\nТем: {topics}, материалов: {materials}",
                     "kk": "<b>{title}</b>\nЕмтихан: {date} (қалған күн: {days})\nФормат: {fmt}\nТақырып: {topics}, материал: {materials}"},
    "btn_rename": {"ru": "✏️ Переименовать", "kk": "✏️ Атауын өзгерту"},
    "btn_edit_date": {"ru": "📅 Дата экзамена", "kk": "📅 Емтихан күні"},
    "btn_delete": {"ru": "🗑 Удалить", "kk": "🗑 Жою"},
    "btn_new_subject": {"ru": "➕ Новый предмет", "kk": "➕ Жаңа пән"},
    "btn_back_subjects": {"ru": "⬅️ Все предметы", "kk": "⬅️ Барлық пәндер"},
    "btn_yes_delete": {"ru": "Да, удалить", "kk": "Иә, жою"},
    "btn_no": {"ru": "Отмена", "kk": "Болдырмау"},
    "ask_new_title": {"ru": "Напишите новое название для «{title}». Отмена — /cancel",
                      "kk": "«{title}» үшін жаңа атау жазыңыз. Болдырмау — /cancel"},
    "ask_new_date": {"ru": "Сейчас экзамен {date}. Напишите новую дату в формате ДД.ММ.ГГГГ. Отмена — /cancel",
                     "kk": "Қазір емтихан {date}. Жаңа күнді КК.АА.ЖЖЖЖ форматында жазыңыз. Болдырмау — /cancel"},
    "renamed": {"ru": "✅ Предмет переименован: «{title}»", "kk": "✅ Пән атауы өзгертілді: «{title}»"},
    "date_changed": {"ru": "✅ Дата экзамена «{title}»: {date}. План подготовки обновлён.",
                     "kk": "✅ «{title}» емтихан күні: {date}. Дайындық жоспары жаңартылды."},
    "confirm_delete": {"ru": "Удалить предмет «{title}»? Вместе с ним удалятся лекции, темы, план и результаты тестов. Это нельзя отменить.",
                       "kk": "«{title}» пәнін жою керек пе? Онымен бірге дәрістер, тақырыптар, жоспар және тест нәтижелері жойылады. Мұны қайтару мүмкін емес."},
    "deleted": {"ru": "🗑 Предмет «{title}» удалён.", "kk": "🗑 «{title}» пәні жойылды."},
    "subjects_manage": {"ru": "Нажмите на предмет, чтобы открыть его: выбрать, переименовать, изменить дату или удалить.",
                        "kk": "Пәнді ашу үшін басыңыз: таңдау, атауын не күнін өзгерту немесе жою."},
    "unknown": {"ru": "Отправьте файл с лекцией или выберите команду. /start — помощь.",
                "kk": "Дәріс файлын жіберіңіз немесе команданы таңдаңыз. /start — көмек."},
    "open_stale": {"ru": "Вопрос устного зачёта из прошлого теста сброшен, чтобы ваше сообщение не записалось как ответ по ошибке. Чтобы ответить, начните тест заново: /test.",
                   "kk": "Бұрынғы ауызша сұрақ жойылды, хабарыңыз қате жауап болып жазылмасын деп. Жауап беру үшін тестті қайта бастаңыз: /test."},
}


# ---------- English ----------
EN = {
    "choose_lang": "Выберите язык / Тілді таңдаңыз / Choose a language:",
    "welcome": ("<b>AI Exam Coach</b>\n\n"
                "I'll help you prepare for your exam using your own course materials:\n"
                "1. /new — add a subject and the exam date\n"
                "2. Send your lectures and syllabus (PDF, DOCX, PPTX or photos)\n"
                "3. I'll pick out the topics and build a day-by-day plan\n"
                "4. Every day — today's topics and a quiz that explains your mistakes\n\n"
                "If the exam is oral, the AI asks open questions: answer in text or with a voice message.\n\n"
                "Commands: /today — today's topics, /test — quiz, /more — one more quiz, /format — exam format, "
                "/plan — plan, /progress — progress, "
                "/review — review weak topics, /final — final quiz, /subjects — subjects, "
                "/edit — rename a subject, change its date or delete it, "
                "/web — open the web app, /lang — language\n\n"
                "<b>Quizizz quizzes:</b> /quiz — the AI writes questions on the topics you pick, "
                "/import — add your own questions, /quizzes — latest quiz"),
    "ask_title": "What is the subject called?",
    "ask_date": "When is the exam? Write the date as DD.MM.YYYY, for example 25.12.2026",
    "bad_date": "I couldn't read that date. Write it as DD.MM.YYYY, for example 25.12.2026",
    "subject_created": ("Subject “{title}” added, exam on {date}.\n\nNow send your lectures and syllabus: "
                        "PDF, DOCX, PPTX files or photos of your notes. You can send several files one by one."),
    "no_subject": "Add a subject first with /new",
    "processing": "📖 “{file}”: reading the material and picking out topics… This takes up to a minute.",
    "processing_step": "📖 “{file}”: {step}…",
    "queued": "⏳ “{file}”: in the queue, I'll process it after the previous files.",
    "too_big": ("“{file}” is larger than 20 MB — Telegram doesn't let bots download such files. "
                "Split the file or upload it through the web app (/web)."),
    "download_failed": "“{file}”: Telegram didn't deliver the file in time. Send it again.",
    "quiz_failed": "Couldn't build the quiz. Try again in a minute.",
    "upload_failed": "“{file}”: couldn't process the file. Send it again a bit later.",
    "topics_found": "Topics found in “{file}”: {n}",
    "btn_plan": "Build a plan",
    "btn_test": "Today's quiz",
    "btn_review": "Review weak topics",
    "btn_web": "Open the web app",
    "more_files": "You can send more files or build the plan.",
    "plan_title": "<b>Study plan: {title}</b>\nExam on {date}, days left: {days}",
    "plan_final": "final practice quiz",
    "plan_review": "review",
    "plan_more": "…and {n} more days. The full plan is in the web app (/web).",
    "no_plan": "There's no plan yet. Upload your materials and tap “Build a plan”.",
    "today_title": "<b>Today's topics — {title}</b>",
    "today_none": "Nothing is planned for today.",
    "today_final": "Today is the final practice quiz on the whole course. Tap /test",
    "generating": "Writing questions from your lectures…",
    "question": "<b>Question {i} of {n}</b>\n\n{text}",
    "right": "✅ Correct!",
    "wrong": "❌ Wrong. The correct answer: {answer}",
    "source": "Source: {src}",
    "result": "<b>Result: {c} of {t}</b>",
    "weak_list": "Weak topics — scheduled for review tomorrow:",
    "all_good": "No weak topics, great work!",
    "progress_title": "<b>Readiness for “{title}”: {r}%</b>",
    "legend": "🟢 learned  🟡 almost  🔴 weak  ⚪ not checked yet",
    "web_link": "Sign-in link for the web app (valid for 15 minutes):\n{url}",
    "subjects_title": "Your subjects (tap one to select it):",
    "subjects_none": "No subjects yet. Add one with /new",
    "subject_selected": "Current subject: {title}",
    "reminder": "📚 <b>{title}</b>: today's topics",
    "error": "⚠️ {msg}",
    "vic_pick": "<b>Quizizz quiz — {title}</b>\nTick the topics the AI should write questions on, then tap “Next”.",
    "vic_no_topics": "This subject has no topics yet. Send your lectures as files first.",
    "vic_all": "Select all",
    "vic_none": "Clear",
    "vic_next": "Next ➡",
    "vic_pick_one": "Pick at least one topic",
    "vic_count": "Topics selected: {n}. How many questions should I write? (up to {max}; type your own with the button below)",
    "vic_generating": "The AI is writing {n} questions on the selected topics… Big quizzes take up to a minute.",
    "vic_list": "<b>{title}</b>\nQuestions: {total}, in the quiz: {inc}. ✅ — goes to Quizizz, ⬜ — doesn't.",
    "vic_buttons": "Tap a question to include or exclude it:",
    "vic_on": "Include all",
    "vic_off": "Exclude all",
    "vic_add": "➕ Add your own questions",
    "vic_more": "🤖 More questions from the AI",
    "vic_export": "📥 File for Quizizz",
    "vic_too_many": "The buttons show the first {n} questions.",
    "vic_none_yet": "No quizzes yet. Create one with /quiz or /import",
    "imp_prompt": ("Send ready-made questions with answers — as text, a file (TXT, DOCX, PDF, XLSX, CSV) "
                   "or photos (several pages in one album is fine). "
                   "The AI understands any clear format, for example:\n\n"
                   "<code>1. What is inflation?\nA) A rise in the general price level *\nB) Falling prices\nC) Rising wages\n\n"
                   "2. Who raises the base rate?\nA) The government\nB) The national bank\nAnswer: B</code>\n\n"
                   "Mark the correct option with an asterisk *, a plus + or an “Answer: …” line. "
                   "The questions will be added to the quiz “{title}”. /cancel — cancel."),
    "imp_questions": "questions",
    "imp_reading": "Reading the questions…",
    "imp_done": "Questions added: {n}",
    "cancelled": "Cancelled.",
    "export_caption": ("Quiz “{title}”, questions: {n}.\n\n<b>How to upload it to Quizizz (Wayground):</b>\n"
                       "1. Sign in at wayground.com (formerly quizizz.com) as a teacher.\n"
                       "2. “Create” → “Assessment”.\n"
                       "3. “Import” → “Spreadsheet” → upload this file.\n"
                       "4. Check the questions, tap “Continue”, then “Publish”.\n\n"
                       "The correct answer is in the Correct Answer column (option number), 30 s per question."),
    "date_past": "The exam date must be in the future.",
    "ask_format": ("What is the exam format?\n\n<b>Test</b> — multiple-choice questions.\n"
                   "<b>Oral exam</b> — open questions: answer in your own words in text or with a voice message, "
                   "and the AI checks your answer against the lecture and grades it."),
    "fmt_test": "📝 Test",
    "fmt_oral": "🎤 Oral exam",
    "format_is": "Exam format: {fmt}. Change it — /format",
    "format_current": "“{title}”: currently {fmt}. Choose the format:",
    "kind_daily": "Today's quiz",
    "kind_extra": "One more quiz (new questions)",
    "kind_review": "Weak topics review",
    "kind_final": "Final quiz",
    "fewer_q": "Your lectures gave {got} distinct questions out of {n}. Upload more material to get more questions.",
    "btn_custom_n": "✏️ Custom number",
    "ask_custom_n": "Type the number of questions, from {min} to {max}:",
    "bad_custom_n": "Please send a whole number from {min} to {max}:",
    "count_test": "<b>{kind}</b>\nHow many questions? (usually {d}, up to {max} — tap «Custom number»)",
    "count_oral": ("<b>{kind}</b> — oral exam\nHow many questions? (usually {d}, up to {max} — tap «Custom number»)\n"
                   "Answer each one in text or with a voice message."),
    "open_hint": "✍️ Type your answer or 🎤 send a voice message.",
    "open_checking": "Checking your answer against the lecture…",
    "open_checking_voice": "Transcribing your voice message and checking the answer…",
    "open_transcript": "🗣 <i>Your answer:</i> {text}",
    "open_saving": "Saving your answer…",
    "open_saved": "✅ Answer saved. Scores and model answers come at the end of the quiz.",
    "open_voice_check": "✅ Answer saved. Check the transcript: if your voice was misheard, "
                        "send a voice message or text again — the last version counts.",
    "btn_next": "Next ➡️",
    "grading": "The AI is checking all your answers…",
    "btn_finish_retry": "🔁 Check again",
    "open_review_title": "<b>Answer review</b>",
    "open_score": "Score: {p}%",
    "open_reference": "<b>Model answer:</b> {text}",
    "voice_too_long": "The voice message is longer than 5 minutes — please answer more briefly.",
    "voice_failed": "Couldn't process the answer. Send it again.",
    "result_open": "Each answer gets 0 to 1 point based on the AI's grade. Total: {p}%",
    "btn_format": "⚙️ Exam format: test / oral",
    "btn_more": "🔁 One more quiz",
    "subject_card": "<b>{title}</b>\nExam: {date} (days left: {days})\nFormat: {fmt}\nTopics: {topics}, materials: {materials}",
    "btn_rename": "✏️ Rename",
    "btn_edit_date": "📅 Exam date",
    "btn_delete": "🗑 Delete",
    "btn_new_subject": "➕ New subject",
    "btn_back_subjects": "⬅️ All subjects",
    "btn_yes_delete": "Yes, delete",
    "btn_no": "Cancel",
    "ask_new_title": "Write a new name for “{title}”. Cancel — /cancel",
    "ask_new_date": "The exam is currently on {date}. Write the new date as DD.MM.YYYY. Cancel — /cancel",
    "renamed": "✅ Subject renamed: “{title}”",
    "date_changed": "✅ Exam date for “{title}”: {date}. The study plan has been updated.",
    "confirm_delete": ("Delete the subject “{title}”? Its lectures, topics, plan and quiz results will be deleted too. "
                       "This can't be undone."),
    "deleted": "🗑 Subject “{title}” deleted.",
    "subjects_manage": "Tap a subject to open it: select, rename, change the date or delete it.",
    "unknown": "Send a lecture file or pick a command. /start — help.",
    "open_stale": "The oral-exam question from an earlier test was cleared, so your message isn't saved as an answer by mistake. To answer, start the test again with /test.",
}
for _key, _text in EN.items():
    TEXTS[_key]["en"] = _text


def t(key: str, lang: str, **kwargs) -> str:
    entry = TEXTS[key]
    text = entry.get(lang) or entry["ru"]
    return text.format(**kwargs) if kwargs else text
