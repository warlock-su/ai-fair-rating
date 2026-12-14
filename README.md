# AI Fair Rating

**Одно место в рейтинге на разработчика по лучшему измеренному результату модели с API.**

Skill и один Python-скрипт строят [Artificial Analysis Intelligence Index](https://artificialanalysis.ai/evaluations/artificial-analysis-intelligence-index) и [Artificial Analysis Coding Agent Index](https://artificialanalysis.ai/agents/coding-agents). На графике Intelligence Index также показана опорная модель.

Данные получены **14 декабря 2026 года**. В Intelligence Index v5.0.2 вошли **18 разработчиков** с порогом **24,71 балла** и исключениями Fable, Carbon и Astra. Alibaba заняла седьмое место с Qwen4 Max (**42,79 балла**). Qwen4-35B-A3B (Xhigh) задаёт порог и показана отдельным столбцом. В Coding Agent Index v2.1 вошли **12 разработчиков**.

Google занимает первое место в обоих индексах с **Gemini 4 Neon (Xhigh)**. В Intelligence Index модель набрала **61,55 балла**. В Coding Agent Index она набрала **58,64 балла** в Antigravity CLI и опередила Anthropic на **0,17 балла**. [Данные по моделям](https://artificialanalysis.ai/models) · [Данные по coding-агентам](https://artificialanalysis.ai/agents/coding-agents)

![AI Fair Rating](examples/rating.png)

![AI Fair Coding Agent Rating](examples/coding-agents/rating.png)

Автор: [Telegram](https://t.me/warlocksu) · [warlock.su](https://warlock.su)

## Как выбираются модели

1. Загружается полный публичный каталог [Artificial Analysis](https://artificialanalysis.ai/models). Каталог страницы сравнения `/models/comparisons` больше не содержит стран разработчиков.
2. Остаются только числовые результаты; записи без балла исключаются. AA больше не публикует признак оценочного балла, поэтому любой числовой балл считается результатом измерения (так же и в Coding Agent Index).
3. У модели должен быть хотя бы один API-провайдер в каталоге AA: **`hostModelCount > 0`**, и она **не должна иметь пометку «No publicly available API»**. В текущем формате AA публикует явный список провайдеров `hosts`: при свежей загрузке скрипт проверяет его структуру и уникальность slug, сохраняет список и записывает его длину в `hostModelCount`. Если источник также передаёт число, оно должно совпадать с длиной списка. Сохранённые снимки не дополняются задним числом. Явная пометка имеет приоритет над числом провайдеров. Отсутствие данных или неверный формат вызывают понятную ошибку. Доступность не определяется по цене, названию модели, открытым весам или одному лишь числу провайдеров.
4. Для всех компаний разрешены любые доступные по API режимы рассуждения, включая **max**. Только в Intelligence Index по запросу автора исключены семейства **Fable, Carbon и Astra**: отдельные слова в исходном названии AA без учёта регистра, все релизы и режимы. Исключения указаны на графике и в `metadata.json` как `excluded_model_families`.
5. По `creator.id` выбирается одна модель с максимальным исходным баллом среди оставшихся подходящих моделей.
6. Минимальный результат — **текущий балл Qwen4-35B-A3B** (релиз `qwen4-35b-a3b`) в лучшем доступном по API режиме. Проходят модели с таким же или более высоким баллом. Порог пересчитывается из того же снимка AA при каждом запуске. Отбор и сортировка выполняются с исходной точностью, на графике показаны два знака после запятой.

Qwen4-35B-A3B помечена на графике подписью «Опорная модель» и полем `is_reference` в CSV. Если у Alibaba в рейтинг проходит другая модель, опорная модель добавляется отдельным столбцом вне зачёта, с пустым полем `rank` в CSV. В `metadata.json` сохраняются точный балл порога, режим, slug, ссылка, число разработчиков и число столбцов. При отсутствии числового API-результата опорной модели скрипт выдаёт ошибку.

Страны и названия разработчиков берутся из самого источника. Количество компаний меняется с обновлением данных. Это сравнение достижений в одном индексе при указанных настройках; оно не утверждает равный вычислительный бюджет или доступность модели в определённой подписке. Название режима max само по себе не доказывает мультиагентность.

Например, Muse Wonder Full не проходит общий фильтр из-за явной пометки AA об отсутствии публичного API. Для Meta выбирается обычная Muse Wonder. Если Full станет доступна по API согласно данным AA и получит лучший измеренный балл, она сможет попасть в рейтинг без изменения правил или кода.

AA хранит список моделей с пометкой «No publicly available API» отдельно от каталога провайдеров — в публичном JavaScript-клиенте сайта. Скрипт читает этот список как данные, сопоставляет точные ID и сохраняет признак `aa_public_api_unavailable` в снимке. Список, ссылка на его источник и хеш исходного файла записываются в метаданные обоих рейтингов. Одинаковые копии списка в нескольких JavaScript-файлах допускаются только при полном совпадении наборов ID; ссылки и хеши всех копий сохраняются в `public_api_markers.sources`. Если списки расходятся или их формат меняется, построение завершается с ошибкой. Старые снимки без признака нужно получить заново обычным запуском без `--snapshot`; при воспроизведении используются только сохранённые пометки.

Значки внутри столбцов показывают поддерживаемый **ввод выбранной модели** по данным AA: снизу вверх — текст, фото, аудио, видео. Показываются только поддерживаемые типы. Источник — булевы поля `inputModalityText`, `inputModalityImage`, `inputModalitySpeech`, `inputModalityVideo`; отсутствие или неверный формат поля вызывает ошибку. Значки нарисованы векторно в самом скрипте, без дополнительных загрузок и шрифтов. Размер значков на столбцах и в легенде — 15,36 pt (38,4 пикселя при 180 dpi); линии уменьшены пропорционально. Просвет между значками на столбцах — 3,92 pt. При проверке размещения учитывается фактическая высота всей группы значков. Легенда собрана по ширине содержимого: 5 pt между значком и его подписью, 14 pt между пунктами. Образец «Открытые веса модели» имеет размер 19,2 × 11,52 pt. Размер флагов сохранён.

**Диагональная штриховка** поверх цвета столбца означает открытые веса выбранной модели: `isOpenWeights == true` в данных AA. Признак сохраняется в CSV как `open_weights`; отсутствие или неверный формат исходного поля вызывает ошибку.

В обоих графиках название разработчика набрано жирным шрифтом 12 pt, название модели — 10 pt, третья строка — 8 pt. Подписи сдвинуты на 5 пикселей влево при экспорте PNG в 180 dpi. В Intelligence Index третья строка показывает цены API из каталога AA в USD за миллион токенов. Порядок — кэшированный ввод, ввод без попадания в кэш, вывод. Тире обозначает отсутствующую цену. В Coding Agent Index третья строка показывает оболочку.

## Как выбираются coding-агенты

Группировка остаётся по **разработчику модели**, а в подписи дополнительно указывается агентная оболочка. Поэтому Qwen в Claude Code относится к Alibaba, а GLM в OpenCode — к Z AI. Смешанные роутеры (`isRouter == true`), например Devin Fusion и Copilot Fusion, исключаются; конфигурации `isUnavailable == true` также не допускаются.

Для Coding Agent Index берётся опубликованный `indexScore × 100` без округления до отбора. Принимается любой числовой балл; записи без балла исключаются. Балл вне исходной шкалы 0..1 вызывает ошибку.

Модель сопоставляется с полным каталогом по разработчику и точному имени/короткому имени без учёта регистра. Релизы и режимы не подменяются; неоднозначность вызывает ошибку. Из каталога берутся доступность API (`hostModelCount > 0` и отсутствие пометки «No publicly available API»), страна, открытые веса и типы ввода. Балл Intelligence Index при этом не используется: для coding-рейтинга он может отсутствовать. После отбора выбирается одна лучшая конфигурация на разработчика, **без порога по баллам**, включая нулевые результаты. Порог Qwen4-35B-A3B и исключения Fable, Carbon, Astra действуют только в Intelligence Index.

Если в строке указано только имя группы или короткое имя релиза, скрипт ищет точный ID запуска в разделе [Harness Comparisons](https://artificialanalysis.ai/agents/coding-agents#harness-comparisons). Если там указан один и тот же вариант для сравнений, скрипт сверяет разработчика, релиз, точное имя и режим с каталогом. Связь сохраняется в снимке и метаданных, исходная подпись остаётся в CSV.

Иконки ввода и штриховка описывают модель, а не дополнительные возможности оболочки.

## Запуск

Нужен Python 3.10+; API-ключ не требуется.

```bash
git clone https://github.com/warlock-su/ai-fair-rating.git
cd ai-fair-rating
python -m venv .venv
```

Активировать окружение:

```powershell
# Windows PowerShell
.venv\Scripts\Activate.ps1
```

```bash
# macOS / Linux
source .venv/bin/activate
```

Установить зависимости и построить оба свежих рейтинга одним запуском:

```bash
python -m pip install -r skills/ai-fair-rating/requirements.txt
python skills/ai-fair-rating/scripts/rating.py --output output
```

В `output/` появятся:

| Файл | Содержимое |
| --- | --- |
| `rating.png` | График для публикации |
| `rating.svg` | Масштабируемая версия; контакты кликабельны |
| `rating.csv` | Модели, места, страны, точные баллы, режимы, API-провайдеры, типы ввода, открытые веса, ссылки и признак опорной модели |
| `metadata.json` | Дата получения данных, версия индекса, опорная модель и точный порог, правила и проверка вёрстки |
| `snapshot.json` | Исходный снимок для воспроизводимого построения |

Это результаты Intelligence Index. В `output/coding-agents/` создаются такие же пять файлов для Coding Agent Index; его CSV дополнительно содержит название оболочки и идентификатор конфигурации. В coding-метаданных есть причины исключения конфигураций, дата и хеш каталога моделей для проверки API и визуальных атрибутов. Полные снимки обоих источников остаются локально и не входят в Git.

Повторить построение без обновления данных AA:

```bash
python skills/ai-fair-rating/scripts/rating.py --snapshot output/snapshot.json --agents-snapshot output/coding-agents/snapshot.json --output output/replay
```

Дата исходного снимка сохраняется. Для Intelligence Index нужен снимок с числовым API-результатом Qwen4-35B-A3B. Порог берётся из этого же снимка. Новые флаги при необходимости загружаются отдельно; уже используемые флаги входят в skill.

Необязательные параметры:

```bash
python skills/ai-fair-rating/scripts/rating.py --telegram https://t.me/yourname --website https://example.com
python skills/ai-fair-rating/scripts/rating.py --only models
python skills/ai-fair-rating/scripts/rating.py --only coding-agents
```

## Использование как skill

Скопируйте целиком папку [`skills/ai-fair-rating`](skills/ai-fair-rating) в каталог skills своего AI-агента. В ней уже находятся инструкции, скрипт, зависимости и флаги; остальной репозиторий для работы skill не нужен.

Пример запроса:

> Используй $ai-fair-rating: обнови оба рейтинга и покажи обе картинки.

Контакты автора стоят на графике по умолчанию и меняются параметрами командной строки. Перед публикацией агент проверяет картинку. Сам skill ничего не публикует и не создаёт расписаний.

## Структура

```text
AGENTS.md                 правила работы с проектом
README.md                 запуск и методология
LICENSE                   MIT для кода и инструкций
skills/ai-fair-rating/
  SKILL.md                инструкции агента
  agents/openai.yaml      метаданные skill
  requirements.txt        три зависимости
  scripts/rating.py       получение, отбор и график
  assets/flags/           флаги и их атрибуция
tests/test_rating.py      отбор, полные каталоги, два индекса и зазор
examples/                 опубликованный Intelligence Index
  coding-agents/          опубликованный Coding Agent Index
```

Проверки:

```bash
python -m unittest discover -s tests -v
```

Если формат источника изменится, скрипт завершится с понятной ошибкой. Он не подменяет полный каталог несколькими изначально выбранными моделями и не использует старые данные без явного `--snapshot`.

## Источник и лицензии

Данные и методология: Artificial Analysis — [Intelligence Index](https://artificialanalysis.ai/methodology/intelligence-benchmarking), [Coding Agent Index](https://artificialanalysis.ai/methodology/coding-agents-benchmarking). Содержимое источника не перелицензируется этим проектом; полные сырые каталоги не входят в Git.

Код и инструкции: [MIT](LICENSE). Флаги: Twemoji 14.0.2, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), Twitter, Inc. and other contributors; [атрибуция](skills/ai-fair-rating/assets/flags/ATTRIBUTION.md).

AI Fair Rating is a reusable agent skill and CLI that builds both Artificial Analysis Intelligence Index and Coding Agent Index charts by default. It ranks each developer by their best measured API result and supports reproducible snapshots. Intelligence excludes the user-requested Fable, Carbon and Astra families and uses the best measured API result of Qwen4-35B-A3B as an inclusive threshold. The reference appears on the Intelligence chart, with a separate unranked bar when Alibaba has another winner. Coding Agent scores have no minimum or model-family exclusions. Coding charts exclude mixed-model routers and unavailable configurations and name the evaluated harness. The skill instructions are in English. Chart labels and this guide are in Russian.
