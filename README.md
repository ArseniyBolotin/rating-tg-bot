# rating-tg-bot

## Автодеплой

После каждого push в `main` [GitHub Actions](https://github.com/ArseniyBolotin/rating-tg-bot/actions/workflows/python-app.yml) запускает тесты с PostgreSQL и проверяет логику обновления. Если они прошли, Actions собирает образ для Linux amd64, проверяет его без сетевого доступа и публикует в GHCR с тегом коммита. Тег `release` получает только текущая версия `main`. Для pull request выполняются только тесты.

VPS раз в минуту проверяет `release`, сверяет его с тегом коммита и вершиной `main` и проверяет запуск с имитацией Telegram. Затем он останавливает старую копию бота, сохраняет дамп PostgreSQL и запускает новую. При ошибке запуска возвращается предыдущий образ, а обновления приостанавливаются. База при откате образа не перезаписывается.

На сервере доступны `mars status`, `mars sync`, `mars pause`, `mars resume` и `mars rollback`. Если изменился каталог `migrations/`, сначала проверьте и примените совместимые миграции вручную. Инструменты в [ops/release](ops/release) для управления сервером устанавливаются отдельно. При публикации обновляется только контейнер бота.

## Имена игроков

`/score Alice 10 Bob 8` и `/score @Alice 10 @Bob 8` продолжают одни и те же рейтинги в текущем чате. Бот убирает начальный `@` перед поиском и записью, сохраняет регистр и выводит ники без упоминаний. Если игрок указан дважды в одной команде, партия не записывается.

При обновлении с V04 остановите запись результатов, сделайте резервную копию и примените [V05](migrations/V05__plain_player_names.sql) одной транзакцией. Миграция обновляет текущие рейтинги, историю, результаты игр и сезонов, а также ники в ответах на опросы. Если два старых ключа совпадают после удаления `@`, проверьте историю соответствующих партий до их объединения. Автоматически выбирать один из двух рейтингов нельзя. После V05 откат к боту, записывающему ники с `@`, требует совместимого состояния БД.

## Команды

Кнопка «Открыть рейтинг» под ответами и опросами в группе открывает рейтинг этой группы. В личном чате с ботом можно выбрать свою группу. Для новой кнопки в старом чате отправьте `/rating`.

Бот передаёт в `startapp` непрозрачный ключ группы. Если Main Mini App выключена, `/start` передаст тот же ключ через адрес кнопки в личном чате. Сервер Mini App отдельно проверяет участие в выбранной группе при каждом запросе.

rating - Get rating leaderboard

score - Save game score

shuffle - /shuffle [mars] player1 player2 ... Shuffle players; "mars" adds a random Mars map. If used as a reply to a poll, shuffles those who voted "✅ Да".

poll - Create participation poll (default question or custom title); options: ✅ Да, ❌ Нет, 👀 Посмотреть результаты

revert - Revert last rating change in this chat

## Запуск в фоне (без демонизации)

Требования:
- Создано виртуальное окружение `.venv-rating` и установлены зависимости:
  ```bash
  python3 -m venv .venv-rating
  source .venv-rating/bin/activate
  pip install -r requirements.txt
  ```
- Файл `config.ini` настроен

Запуск:
```bash
cd /path/to/rating-tg-bot
. .venv-rating/bin/activate
PYTHONPATH=$(pwd) nohup python -m src.main > rating-bot.log 2>&1 &
echo $! > rating-bot.pid
```

Проверка:
```bash
tail -f rating-bot.log
```

Остановка:
```bash
kill $(cat rating-bot.pid)
```

Перезапуск:
```bash
kill $(cat rating-bot.pid) || true
sleep 1
PYTHONPATH=$(pwd) nohup python -m src.main > rating-bot.log 2>&1 &
echo $! > rating-bot.pid
```

Тесты:
```bash
source .venv-test/bin/activate && PYTHONPATH=. pytest
```
