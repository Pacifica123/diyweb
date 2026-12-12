# Развёртывание DIYWEB

[README](../README.md) · [Архитектура](archt.md) · [Результаты пилота](test.md)

Команды запуска выполняются обычным пользователем из корня Git-репозитория, где лежат `diyweb` и `searxng`. После клонирования сборка не нужна. devctl используется для разработки.

## Переход с пилота

Оставьте существующие `~/.config/diyweb/` и контейнер `diyweb-searxng` на месте. Запустите из нового каталога `./diyweb --doctor`, затем `./searxng status`. При статусе `running` можно сразу выполнить `./diyweb`. Изменённые правила и настройки сохранятся, если оставить прежнее значение `XDG_CONFIG_HOME`.

## Зависимости

Для штатного запуска нужны Wayland, Python ≥ 3.11 и WPE WebKit ≥ 2.54 с WPEPlatform и GObject Introspection. Версию в своей ветке Arch или Manjaro можно узнать через `pacman -Si wpewebkit`. Используйте согласованные версии пакетов из своей ветки.

```bash
sudo pacman -S --needed wpewebkit python python-gobject python-dnspython gtk3 glib-networking ca-certificates openssl
./diyweb --doctor
```

`--doctor` проверяет импорты и профиль без сети. Значение `WAYLAND_DISPLAY` показывает выбранный дисплей. Фактическое соединение с ним проверяется при открытии окна.

## Первый запуск

**Локальный поиск.** Для скрипта `searxng` нужны Docker и curl. На машине с уже настроенным Docker достаточно проверить доступ командой `docker info`. На новой машине с systemd установите пакеты и запустите службу, если используете системный Docker.

```bash
sudo pacman -S --needed docker curl
sudo systemctl start docker
docker info
```

Запускайте следующие команды после того, как `docker info` заработает от обычного пользователя.

```bash
./searxng up
./diyweb --smoke
./diyweb --doh example.org
./diyweb
```

**Свой SearXNG.** Docker на клиенте не нужен. Выполните `./diyweb --init` и откройте `config.toml` в выведенном каталоге. В существующей секции `[search]` задайте `base` с корнем или префиксом своего экземпляра. Поддерживаются публичный HTTPS и локальный HTTP по точному IP `127.0.0.1` или `[::1]`. Для локального экземпляра на другом порту укажите порт явно. Затем выполните `./diyweb --smoke` и `./diyweb`.

## Управление поисковым сервисом

- `./searxng up` запускает контейнер `diyweb-searxng` на `127.0.0.1:8888`, ждёт форму поиска. При первом запуске используется `docker.io/searxng/searxng:latest`. Для фиксации версии задайте полный образ с тегом или digest в `DIYWEB_SEARXNG_IMAGE` до создания контейнера.
- `./searxng status`, `./searxng logs`, `./searxng down` показывают состояние, последние строки журнала и останавливают сервис соответственно. Закрытие браузера оставляет SearXNG запущенным. Тома `diyweb-search-config` и `diyweb-search-cache` сохраняются.
- Если порт занят, не останавливайте чужой сервис. Можно использовать свой экземпляр SearXNG. Для смены порта встроенного варианта до создания контейнера измените URL и привязку порта в `searxng`, затем `search.base`.

Для воспроизводимого первого запуска можно выбрать образ по digest из [приёмки](test.md). Команда задаёт образ только при создании контейнера. Уже существующий контейнер будет запущен с прежним образом.

```bash
DIYWEB_SEARXNG_IMAGE=docker.io/searxng/searxng@sha256:90a1434f9681b174675c183054238a37c55da9dac86bd4b0cec14045093eac4b ./searxng up
```

## Управление

| Команда | Действие |
| --- | --- |
| Ctrl+L или F6 | Показать текущий URL, ввести адрес или запрос, увидеть счётчики |
| Enter / Esc в панели | Открыть / отменить |
| Alt+← / Alt+→ | Назад / вперёд |
| Alt+Home | SearXNG |
| Ctrl+R или F5 / Esc | Перезагрузить / остановить загрузку |
| Ctrl+плюс / Ctrl+минус / Ctrl+0 | Масштаб, сброс к значению профиля |
| Ctrl+Q или Ctrl+W | Выход |

Ввод `example.org` открывает HTTPS. Запрос `?example.org` ищет строку как текст. Можно запускать с аргументом, например `./diyweb 'WPE WebKit'` или `./diyweb https://example.org`. Запросы из панели и командной строки идут через GET на `/search?q=…`. Строка может попасть в историю, журнал сервера или список процессов. У самой формы SearXNG свои настройки.

Панель адреса — отдельное окно GTK. На странице нет постоянной панели навигации. В заголовке показывается хост. Ссылки с открытием нового окна по действию пользователя обрабатываются в текущем окне. Нет вкладок, менеджера загрузок и UI для выдачи разрешений. Запросы разрешений отклоняются, WebRTC и захват медиа выключены.

## Настройка

При запуске создаются недостающие файлы в `${XDG_CONFIG_HOME:-$HOME/.config}/diyweb/`. Изменения применяются после перезапуска. Существующие файлы сохраняются.

| Файл | Назначение |
| --- | --- |
| config.toml | Адрес SearXNG, пара URL и IP для DoH, запросы AAAA, режим сеанса и масштаб |
| block.txt | Блокировка доменов и их поддоменов. В комплекте 30 стартовых записей |
| allow.txt | Исключения для доменов и их поддоменов, приоритет выше блокировки |

Одна строка содержит один домен или точный IP. Комментарии начинаются с `#`. Допустимы IDN. Wildcard, hosts и синтаксис Adblock не поддерживаются. Для отключения фильтра очистите содержимое block.txt. Отсутствующий файл восстановится из defaults. Некоторые правила могут ломать аналитику, авторизацию или встроенные виджеты.

```bash
./diyweb --check pixel.doubleclick.net     # BLOCK
./diyweb --check example.org               # ALLOW
```

Для другого профиля задайте, например, `XDG_CONFIG_HOME="$HOME/.config/diyweb-lab" ./diyweb`. При `ephemeral = true` используется временный NetworkSession. При `false` каталоги данных и кэша находятся под XDG_DATA_HOME и XDG_CACHE_HOME в подкаталоге diyweb. Для разделения постоянных данных задайте и эти переменные. Временный сеанс браузера не очищает данные SearXNG.

## Проверки и диагностика

```bash
/usr/bin/python3 -B -m unittest discover -s tests -v
/usr/bin/python3 -B tests/wpe.py
./diyweb --smoke
/usr/bin/python3 -B tests/search.py
./diyweb --doh example.org
./diyweb https://example.org
```

| Наблюдение | Следующий шаг |
| --- | --- |
| Ошибка автономных тестов | Проверьте `/usr/bin/python3`, dnspython, openssl и доступ к локальным TCP-сокетам. Docker, дисплей и внешний DNS для этих тестов не нужны |
| Не проходит `tests/wpe.py` | Проверьте версию WPE, наличие typelib и сообщения bubblewrap. Тест использует headless, временную страницу и фиктивный трекер |
| Нет поля поиска в `--smoke` | Для локального контейнера посмотрите `./searxng status` и `./searxng logs`. Для своего сервера проверьте `search.base` и наличие поля `q` в HTML |
| Не проходит `tests/search.py` | Нужен локальный SearXNG со встроенным обработчиком `random uuid`. Внешняя выдача проверяется отдельно |
| Отказ `--doh` | Проверьте пару URL и IP, доступность TCP-порта сервера, время системы и доверенные корни. Порт по умолчанию 443 |
| Не открывается окно | Проверьте `WAYLAND_DISPLAY` и запуск в пользовательском сеансе. В X11 можно попробовать вложенный Weston |
| `Permission denied` при запуске скриптов из ZIP или UserTestSpace | В каталоге копии выполните `chmod 755 diyweb searxng`. Для обычного Git-клона права уже записаны в коммите |

Для X11 можно попробовать вложенный Weston. Установите `weston`, в одном терминале выполните `weston -B x11 --socket=diyweb-0`, во втором — `WAYLAND_DISPLAY=diyweb-0 ./diyweb`. Вариант не проверен.

## Работа через devctl

Для нового проекта нужен отдельный workspace и пустой удалённый репозиторий. Пример инициализации из каталога workspace при заданной переменной `REPO_URL` с адресом Git-репозитория владельца.

```bash
devctl init --project project --create-project --git-init --branch main --remote-url "$REPO_URL"
```

Если workspace настроен, пропустите инициализацию. Проверьте адрес `origin` и ветку в проекте. Поместите ZIP в `patches/` и из корня workspace выполните следующие команды.

```bash
devctl plan
devctl start
```

Стартовый патч предназначен для чистого проекта. Пути из `files/` накладываются целиком, включая `README.md` и `.gitignore`. Патч не привязан к чужой ветке или SHA. Для проверок нужны системный Python с dnspython, Bash, chmod и openssl. Сервисы при применении не запускаются. Коммит и push выполняет devctl по настройкам workspace. Для локальной проверки без публикации есть `devctl start --no-push`.

## Справочные материалы

[WPEPlatform](https://wpewebkit.org/blog/2026-10-06-wpe-platform.html) · [Пакет Arch](https://archlinux.org/packages/extra/x86_64/wpewebkit/) · [Контейнер SearXNG](https://docs.searxng.org/admin/installation-docker.html) · [Search API](https://docs.searxng.org/dev/search_api.html) · [DNS wire format](https://developers.cloudflare.com/1.1.1.1/encryption/dns-over-https/make-api-requests/dns-wireformat/)
