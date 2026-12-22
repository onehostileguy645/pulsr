"""Что нового в каждой версии — показывается окошком после обновления и попадает на сайт."""
# ruff: noqa: E501 — фразы для людей не переносим посреди предложения

from __future__ import annotations

CHANGES: dict[str, dict[str, list[str]]] = {
    "3.1.2": {
        "uk": [
            "«Комп’ютер вимикався сам» тепер рахується чесно: запуски програми, сон і звичайне вимкнення більше не додають зайвих «разів».",
            "Pulsr помічає, якщо комп’ютер вимкнувся через перегрів, і підказує, що зробити.",
            "У «Журналі» — місцевий час, і це момент, коли комп’ютер вимкнувся, а не коли його знову ввімкнули.",
            "Вікно на весь екран більше не завмирає, пам’ятає свій розмір і не відкривається само під час увімкнення комп’ютера.",
        ],
        "ru": [
            "«Компьютер выключался сам» теперь считается честно: запуски программы, сон и обычное выключение больше не добавляют лишних «раз».",
            "Pulsr замечает, если компьютер выключился из-за перегрева, и подсказывает, что сделать.",
            "В «Журнале» — местное время, и это момент, когда компьютер выключился, а не когда его снова включили.",
            "Окно на весь экран больше не замирает, помнит свой размер и не открывается само при включении компьютера.",
        ],
        "en": [
            "«The computer turned off by itself» is now counted fairly: starting Pulsr, sleep and normal shutdowns no longer add extra times.",
            "Pulsr notices when the computer shut down because of overheating and tells you what to do.",
            "«Log» shows your local time, and it is the moment the computer turned off, not when it was started again.",
            "A maximized window no longer freezes, remembers its size and does not open by itself when the computer starts.",
        ],
        "uz": [
            "«Kompyuter o‘zi o‘chib qoldi» endi to‘g‘ri hisoblanadi: dasturni ishga tushirish, uyqu va oddiy o‘chirish ortiqcha «marta» qo‘shmaydi.",
            "Pulsr kompyuter qizib ketgani tufayli o‘chganini sezadi va nima qilish kerakligini aytadi.",
            "«Jurnal»da mahalliy vaqt ko‘rsatiladi va bu kompyuter o‘chgan payt, qayta yoqilgan payt emas.",
            "Butun ekranga ochilgan oyna endi qotib qolmaydi, o‘lchamini eslab qoladi va kompyuter yonganda o‘zi ochilmaydi.",
        ],
        "es": [
            "«El ordenador se apagó solo» ahora se cuenta bien: abrir Pulsr, la suspensión y los apagados normales ya no suman veces de más.",
            "Pulsr detecta si el ordenador se apagó por sobrecalentamiento y te dice qué hacer.",
            "«Registro» muestra la hora local, y es el momento en que se apagó el ordenador, no cuando se volvió a encender.",
            "La ventana maximizada ya no se queda congelada, recuerda su tamaño y no se abre sola al encender el ordenador.",
        ],
        "zh": [
            "“电脑自己关机了”现在统计准确：打开 Pulsr、睡眠和正常关机不再多算次数。",
            "电脑因过热而关机时，Pulsr 会发现并告诉你该怎么做。",
            "“日志”显示本地时间，而且是电脑关机的时刻，不是再次开机的时刻。",
            "最大化的窗口不再卡住，会记住大小，开机时也不会自己弹出。",
        ],
        "ko": [
            "‘컴퓨터가 저절로 꺼졌습니다’를 이제 정확하게 셉니다: Pulsr 실행, 절전, 일반 종료는 횟수에 더해지지 않습니다.",
            "컴퓨터가 과열 때문에 꺼지면 Pulsr가 알아차리고 무엇을 해야 하는지 알려 줍니다.",
            "‘로그’에는 현지 시간이 표시되며, 다시 켠 시각이 아니라 컴퓨터가 꺼진 시각입니다.",
            "최대화한 창이 더 이상 멈추지 않고, 크기를 기억하며, 컴퓨터를 켤 때 저절로 열리지 않습니다.",
        ],
        "ja": [
            "「パソコンがひとりでに電源オフになりました」の回数が正しくなりました：Pulsr の起動、スリープ、ふつうのシャットダウンは数えません。",
            "過熱で電源が切れたとき、Pulsr が気づいて、どうすればよいかを教えます。",
            "「ログ」は現地時間で、もう一度電源を入れた時刻ではなく、電源が切れた時刻を表示します。",
            "最大化したウィンドウが固まらなくなり、大きさを覚え、パソコンの起動時に勝手に開かなくなりました。",
        ],
        "hi": [
            "«कंप्यूटर अपने आप बंद हो गया» अब सही गिना जाता है: Pulsr खोलना, स्लीप और सामान्य शट डाउन अब गिनती नहीं बढ़ाते।",
            "अगर कंप्यूटर ज़्यादा गर्मी के कारण बंद हुआ, तो Pulsr यह पहचान लेता है और बताता है कि क्या करना है।",
            "«लॉग» में स्थानीय समय दिखता है, और यह वह समय है जब कंप्यूटर बंद हुआ, न कि जब उसे दोबारा चालू किया गया।",
            "पूरी स्क्रीन वाली विंडो अब नहीं अटकती, अपना आकार याद रखती है और कंप्यूटर चालू होने पर अपने आप नहीं खुलती।",
        ],
    },
    "3.1.1": {
        "uk": [
            "У «Налаштуваннях» → «Про програму» з’явилася кнопка «Пригостити кавою»: якщо Pulsr допомагає, можна залишити автору чайові на Boosty.",
        ],
        "ru": [
            "В «Настройках» → «О программе» появилась кнопка «Угостить кофе»: если Pulsr помогает, можно оставить автору чаевые на Boosty.",
        ],
        "en": [
            "«Settings» → «About» now has a «Buy a coffee» button: if Pulsr helps you, you can leave the author a tip on Boosty.",
        ],
        "uz": [
            "«Sozlamalar» → «Dastur haqida» bo‘limida «Qahva olib berish» tugmasi paydo bo‘ldi: Pulsr foydali bo‘lsa, Boosty’da muallifga choy puli qoldirishingiz mumkin.",
        ],
        "es": [
            "En «Ajustes» → «Acerca de» hay un botón «Invitar a un café»: si Pulsr te ayuda, puedes dejar una propina al autor en Boosty.",
        ],
        "zh": [
            "“设置”→“关于”中新增“请喝咖啡”按钮：如果 Pulsr 对你有帮助，可以在 Boosty 上打赏作者。",
        ],
        "ko": [
            "‘설정’ → ‘정보’에 ‘커피 사 주기’ 버튼이 생겼습니다: Pulsr가 도움이 되었다면 Boosty에서 개발자에게 팁을 남길 수 있습니다.",
        ],
        "ja": [
            "「設定」→「情報」に「コーヒーをおごる」ボタンが加わりました：Pulsr が役に立ったら、Boosty で作者にチップを送れます。",
        ],
        "hi": [
            "«सेटिंग्स» → «जानकारी» में नया «कॉफ़ी पिलाएँ» बटन है: अगर Pulsr आपकी मदद करता है, तो आप Boosty पर लेखक को टिप दे सकते हैं।",
        ],
    },
    "3.1.0": {
        "uk": [
            "На картці «Процесор» тепер видно його модель, а в «Налаштуваннях» — нова картка «Цей комп’ютер»: процесор, відеокарта, пам’ять і Windows, з кнопкою «Скопіювати».",
        ],
        "ru": [
            "На карточке «Процессор» теперь видна его модель, а в «Настройках» — новая карточка «Этот компьютер»: процессор, видеокарта, память и Windows, с кнопкой «Скопировать».",
        ],
        "en": [
            "The «Processor» card now shows its model, and «Settings» has a new «This computer» card: processor, graphics card, memory and Windows, with a «Copy» button.",
        ],
        "uz": [
            "«Protsessor» kartasida endi uning modeli ko‘rinadi, «Sozlamalar»da esa yangi «Bu kompyuter» kartasi bor: protsessor, videokarta, xotira va Windows, «Nusxa olish» tugmasi bilan.",
        ],
        "es": [
            "La tarjeta «Procesador» ahora muestra su modelo, y en «Ajustes» hay una nueva tarjeta «Este ordenador»: procesador, tarjeta gráfica, memoria y Windows, con un botón «Copiar».",
        ],
        "zh": [
            "“处理器”卡片现在会显示型号；“设置”里新增“这台电脑”卡片：处理器、显卡、内存和 Windows，并带有“复制”按钮。",
        ],
        "ko": [
            "‘프로세서’ 카드에 이제 모델명이 표시되고, ‘설정’에 ‘이 컴퓨터’ 카드가 새로 생겼습니다: 프로세서, 그래픽 카드, 메모리, Windows와 ‘복사’ 버튼.",
        ],
        "ja": [
            "「プロセッサー」カードにモデル名が表示されるようになり、「設定」に新しい「このコンピューター」カードが加わりました：プロセッサー、グラフィックカード、メモリ、Windows と「コピー」ボタン。",
        ],
        "hi": [
            "«प्रोसेसर» कार्ड पर अब उसका मॉडल दिखता है, और «सेटिंग्स» में नया «यह कंप्यूटर» कार्ड है: प्रोसेसर, ग्राफ़िक्स कार्ड, मेमोरी और Windows, «कॉपी करें» बटन के साथ।",
        ],
    },
    "3.0.1": {
        "uk": ["Нова адреса сайту: pulsr-delta.vercel.app. Оновлення тепер приходять звідти."],
        "ru": ["Новый адрес сайта: pulsr-delta.vercel.app. Обновления теперь приходят оттуда."],
        "en": ["New website address: pulsr-delta.vercel.app. Updates now come from there."],
    },
    "3.0.0": {
        "uk": [
            "Нове ім’я: тепер програма називається Pulsr. Історія, налаштування, ярлик і автозапуск перенесені самі.",
            "Стара назва pcdoctor вже була зайнята іншою компанією.",
        ],
        "ru": [
            "Новое имя: теперь программа называется Pulsr. История, настройки, ярлык и автозапуск перенесены сами.",
            "Старое название pcdoctor уже было занято другой компанией.",
        ],
        "en": [
            "A new name: the app is now called Pulsr. Your history, settings, shortcut and autostart moved over by themselves.",
            "The old name pcdoctor was already used by another company.",
        ],
        "uz": [
            "Yangi nom: dastur endi Pulsr deb ataladi. Tarix, sozlamalar, yorliq va avtomatik ishga tushish o‘zi ko‘chirildi.",
            "Eski pcdoctor nomi boshqa kompaniyaga tegishli edi.",
        ],
        "es": [
            "Nuevo nombre: el programa ahora se llama Pulsr. El historial, los ajustes, el acceso directo y el inicio automático se han trasladado solos.",
            "El nombre antiguo, pcdoctor, ya lo usaba otra empresa.",
        ],
        "zh": [
            "新名字：程序现在叫 Pulsr。历史记录、设置、快捷方式和自动启动都已自动迁移。",
            "旧名字 pcdoctor 已被另一家公司使用。",
        ],
        "ko": [
            "새 이름: 이제 프로그램 이름은 Pulsr입니다. 기록, 설정, 바로 가기, 자동 시작이 자동으로 옮겨졌습니다.",
            "예전 이름 pcdoctor는 이미 다른 회사가 쓰고 있었습니다.",
        ],
        "ja": [
            "新しい名前：プログラムの名前は Pulsr になりました。履歴、設定、ショートカット、自動起動は自動で引き継がれました。",
            "以前の名前 pcdoctor はすでに別の会社が使っていました。",
        ],
        "hi": [
            "नया नाम: अब प्रोग्राम का नाम Pulsr है। इतिहास, सेटिंग्स, शॉर्टकट और ऑटोस्टार्ट अपने-आप आ गए।",
            "पुराना नाम pcdoctor पहले से एक दूसरी कंपनी इस्तेमाल कर रही थी।",
        ],
    },
    "2.8.0": {
        "uk": [
            "Нова вкладка «Налаштування»: мова, темна тема, великий текст, спостереження у фоні, оновлення й щотижнева сводка — усе в одному місці.",
            "Кнопка «Перевірити зараз» шукає нову версію одразу.",
            "Ще п’ять мов: іспанська, китайська, корейська, японська й гінді.",
        ],
        "ru": [
            "Новая вкладка «Настройки»: язык, тёмная тема, крупный текст, наблюдение в фоне, обновления и сводка раз в неделю — всё в одном месте.",
            "Кнопка «Проверить сейчас» ищет новую версию сразу.",
            "Ещё пять языков: испанский, китайский, корейский, японский и хинди.",
        ],
        "en": [
            "A new «Settings» tab: language, dark theme, larger text, background watching, updates and the weekly summary — all in one place.",
            "The «Check now» button looks for a new version right away.",
            "Five more languages: Spanish, Chinese, Korean, Japanese and Hindi.",
        ],
        "uz": [
            "Yangi «Sozlamalar» bo‘limi: til, qorong‘i mavzu, katta matn, fonda kuzatish, yangilanishlar va haftalik xulosa — hammasi bir joyda.",
            "«Hozir tekshirish» tugmasi yangi versiyani darhol qidiradi.",
            "Yana beshta til: ispan, xitoy, koreys, yapon va hind.",
        ],
        "es": [
            "Nueva pestaña «Ajustes»: idioma, tema oscuro, texto grande, vigilancia en segundo plano, actualizaciones y resumen semanal, todo en un sitio.",
            "El botón «Comprobar ahora» busca una versión nueva al momento.",
            "Cinco idiomas más: español, chino, coreano, japonés e hindi.",
        ],
        "zh": [
            "新的“设置”页面：语言、深色主题、大字体、后台监测、更新和每周总结，全都在一个地方。",
            "“立即检查”按钮可以马上查找新版本。",
            "新增五种语言：西班牙语、中文、韩语、日语和印地语。",
        ],
        "ko": [
            "새 ‘설정’ 탭: 언어, 어두운 테마, 큰 글자, 백그라운드 감시, 업데이트, 주간 요약을 한곳에서.",
            "‘지금 확인’ 버튼으로 새 버전을 바로 찾습니다.",
            "언어 다섯 개 추가: 스페인어, 중국어, 한국어, 일본어, 힌디어.",
        ],
        "ja": [
            "新しい「設定」タブ：言語、ダークテーマ、大きな文字、バックグラウンドの見守り、更新、週ごとのまとめがひとまとめに。",
            "「今すぐ確認」ボタンで新しいバージョンをすぐに探せます。",
            "5つの言語を追加：スペイン語、中国語、韓国語、日本語、ヒンディー語。",
        ],
        "hi": [
            "नया «सेटिंग्स» टैब: भाषा, डार्क थीम, बड़ा टेक्स्ट, बैकग्राउंड निगरानी, अपडेट और साप्ताहिक सारांश — सब एक जगह।",
            "«अभी जाँचें» बटन नया वर्शन तुरंत ढूँढता है।",
            "पाँच नई भाषाएँ: स्पेनिश, चीनी, कोरियाई, जापानी और हिन्दी।",
        ],
    },
    "2.7.0": {
        "uk": [
            "Тепер видно, чому комп’ютер вимкнувся сам: зникло живлення, він завис і його вимкнули кнопкою, збій сну, синій екран або помилки заліза.",
            "Поради в «Що знайдено» підібрані саме під цю причину. Для системного блока при зникненні живлення є порада про блок живлення.",
        ],
        "ru": [
            "Теперь видно, почему компьютер выключился сам: пропало питание, он завис и его выключили кнопкой, сбой сна, синий экран или ошибки железа.",
            "Советы в «Что найдено» подобраны именно под эту причину. Для системного блока при пропаже питания есть совет про блок питания.",
        ],
        "en": [
            "You can now see why the computer shut down by itself: power was lost, it froze and was turned off with the button, a sleep failure, a blue screen or hardware errors.",
            "The steps in «What was found» match that cause. For a desktop, a power loss also brings a tip about the power supply.",
        ],
        "uz": [
            "Endi kompyuter nega o‘zi o‘chgani ko‘rinadi: tok o‘chdi, qotib qoldi va tugma bilan o‘chirildi, uyqu nosozligi, ko‘k ekran yoki qurilma xatolari.",
            "«Nima topildi»dagi maslahatlar aynan shu sababga moslangan. Stol kompyuterida tok o‘chganda quvvat bloki haqida maslahat ham bor.",
        ],
    },
    "2.6.0": {
        "uk": [
            "Усе вікно намальоване заново з рівними, гладкими краями: картки, кнопки, перемикачі, смужки й кружечки.",
            "Унизу вікна видно версію програми.",
            "Автозапуск тепер видно в Диспетчері завдань → «Автозавантаження»: там його можна ввімкнути або вимкнути.",
        ],
        "ru": [
            "Всё окно нарисовано заново с ровными, гладкими краями: карточки, кнопки, переключатели, полоски и кружочки.",
            "Внизу окна видна версия программы.",
            "Автозапуск теперь виден в Диспетчере задач → «Автозагрузка»: там его можно включить или выключить.",
        ],
        "en": [
            "The whole window is redrawn with smooth, even edges: cards, buttons, switches, bars and dots.",
            "The program version is shown at the bottom of the window.",
            "Autostart now shows in Task Manager → Startup apps, where it can be turned on or off.",
        ],
        "uz": [
            "Butun oyna tekis, silliq qirralar bilan qayta chizildi: kartalar, tugmalar, almashtirgichlar, chiziqlar va doirachalar.",
            "Oyna pastida dastur versiyasi ko‘rinadi.",
            "Avtoyuklanish endi Vazifalar dispetcheri → «Avtoyuklanish»da ko‘rinadi: u yerda uni yoqish yoki o‘chirish mumkin.",
        ],
    },
    "2.5.2": {
        "uk": [
            "Оновлення приходять швидше: програма перевіряє сайт кожні 15 хвилин і щоразу, коли ви відкриваєте вікно.",
        ],
        "ru": [
            "Обновления приходят быстрее: программа проверяет сайт каждые 15 минут и каждый раз, когда вы открываете окно.",
        ],
        "en": [
            "Updates arrive sooner: the program checks its website every 15 minutes and whenever you open the window.",
        ],
        "uz": [
            "Yangilanishlar tezroq keladi: dastur saytni har 15 daqiqada va har safar oynani ochganingizda tekshiradi.",
        ],
    },
    "2.5.1": {
        "uk": [
            "Перемикач мови став охайнішим: рівні заокруглення, значок глобуса і плавний список.",
        ],
        "ru": [
            "Переключатель языка стал аккуратнее: ровные скругления, значок глобуса и плавный список.",
        ],
        "en": [
            "The language switch looks neater: smooth rounded edges, a globe icon and a softly appearing list.",
        ],
        "uz": [
            "Til almashtirgich chiroyliroq bo‘ldi: tekis burchaklar, globus belgisi va yumshoq ochiladigan ro‘yxat.",
        ],
    },
    "2.5.0": {
        "uk": [
            "Нова версія тепер помітна одразу: справа внизу вікна з’являється картка «Оновити», а коли вікно сховане — сповіщення Windows, яке можна натиснути.",
            "Програма перевіряє оновлення кожні пів години.",
            "Мову тепер вибирають зі списку вгорі вікна.",
            "Додано узбецьку мову (O‘zbekcha).",
        ],
        "ru": [
            "Новая версия теперь заметна сразу: справа внизу окна появляется карточка «Обновить», а когда окно спрятано — уведомление Windows, на которое можно нажать.",
            "Программа проверяет обновления каждые полчаса.",
            "Язык теперь выбирают из списка вверху окна.",
            "Добавлен узбекский язык (O‘zbekcha).",
        ],
        "en": [
            "A new version is noticed right away: an «Update» card appears at the bottom right of the window, and a clickable Windows notification when the window is hidden.",
            "The program checks for updates every half hour.",
            "The language is now picked from a list at the top of the window.",
            "Uzbek (O‘zbekcha) has been added.",
        ],
        "uz": [
            "Yangi versiya darhol ko‘rinadi: oynaning pastki o‘ng burchagida «Yangilash» kartasi chiqadi, oyna yashirin bo‘lsa — bosish mumkin bo‘lgan Windows bildirishnomasi.",
            "Dastur yangilanishlarni har yarim soatda tekshiradi.",
            "Til endi oyna tepasidagi ro‘yxatdan tanlanadi.",
            "O‘zbek tili qo‘shildi.",
        ],
    },
    "2.4.1": {
        "uk": [
            "Збільшений графік тепер один на весь екран: інші плавно ховаються й так само повертаються.",
            "Програма запам’ятовує розмір і місце вікна та вкладку, де ви були.",
            "Швидкі клавіші: Ctrl+1…5 — вкладки, F5 — оновити, Esc — зменшити графік.",
            "Звіт для ШІ: помічник відповідає коротше й зрозуміліше, з оцінкою-світлофором і планом.",
            "Напис «пауза / у реальному часі» змінюється одразу.",
        ],
        "ru": [
            "Увеличенный график теперь один на весь экран: остальные плавно прячутся и так же возвращаются.",
            "Программа запоминает размер и место окна и вкладку, где вы были.",
            "Быстрые клавиши: Ctrl+1…5 — вкладки, F5 — обновить, Esc — уменьшить график.",
            "Отчёт для ИИ: помощник отвечает короче и понятнее, с оценкой-светофором и планом.",
            "Надпись «пауза / в реальном времени» меняется сразу.",
        ],
        "en": [
            "An enlarged chart now has the screen to itself: the others slide away and come back smoothly.",
            "The program remembers the window size, position and the tab you were on.",
            "Shortcuts: Ctrl+1…5 — tabs, F5 — refresh, Esc — shrink the chart.",
            "AI report: the assistant answers shorter and clearer, with a traffic-light verdict and a plan.",
            "The «paused / live» label switches right away.",
        ],
    },
    "2.4.0": {
        "uk": [
            "Програма оновлюється сама: нові версії завантажуються й ставляться без вашої участі.",
            "Графіки в «Історії» збільшуються натисканням, ще одне натискання — назад.",
            "Сторінки прокручуються плавніше.",
            "Коли вікно згорнуте, Windows нагадує, що Pulsr працює у фоні.",
            "Після кожного оновлення — оце віконце з новинками.",
        ],
        "ru": [
            "Программа обновляется сама: новые версии скачиваются и ставятся без вашего участия.",
            "Графики в «Истории» увеличиваются нажатием, ещё одно нажатие — обратно.",
            "Страницы прокручиваются плавнее.",
            "Когда окно свёрнуто, Windows напоминает, что Pulsr работает в фоне.",
            "После каждого обновления — вот это окошко с новинками.",
        ],
        "en": [
            "The program updates itself: new versions download and install on their own.",
            "Charts in «History» grow when clicked; click again to put them back.",
            "Smoother page scrolling.",
            "When the window is minimized, Windows reminds you Pulsr runs in the background.",
            "After every update — this little window with what's new.",
        ],
    },
    "2.3.0": {
        "uk": ["Батарея, інтернет, «Порядок» (місце й автозавантаження), великий текст."],
        "ru": ["Батарея, интернет, «Порядок» (место и автозагрузка), крупный текст."],
        "en": ["Battery, internet, «Tidy up» (disk space and startup), larger text."],
    },
}


CARD_LIMIT = 300  # больше знаков карточка обновления не показывает (update.parse)


def items(version: str, lang: str) -> list[str]:
    entry = CHANGES.get(version) or {}
    return entry.get(lang) or entry.get("en") or []


def summary(version: str, lang: str) -> str:
    """Главное — для карточки «Вышла новая версия»: целые пункты, сколько поместится, чтобы
    текст не обрывался на полуслове. Полный список — в окошке «Что нового»."""
    text = ""
    for line in items(version, lang):
        if text and len(text) + 1 + len(line) > CARD_LIMIT:
            break
        text = f"{text} {line}".strip()
    return text
