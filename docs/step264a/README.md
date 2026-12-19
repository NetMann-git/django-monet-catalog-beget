# mooneta.ru · шаг 264а · исправление выбора полей

Устанавливается на ПК поверх шага 264, 265, 266 или 267. Миграций нет.
В архиве шага 264 панель скрывалась при нуле расхождений. Теперь всегда
видны версия, обе кнопки и пояснение. Открытые ранее файлы HTML остаются прежними.

Распакуйте в F:\Patches\monet-catalog с сохранением папки step264a.

```powershell
Set-Location 'F:\Projects\mooneta.ru\public_html\monet-catalog'
.\.venv\Scripts\Activate.ps1
$patch = 'F:\Patches\monet-catalog\step264a'
python "$patch\apply_patch.py" --check
if ($LASTEXITCODE -eq 0) { python "$patch\apply_patch.py" --apply }
```

## Выбор полей из уже созданного плана

```powershell
$dir = 'F:\Projects\mooneta.ru'
$plan = "$dir\merge264\plan.json"
$out = "$dir\fields-$(Get-Date -Format 'yyyyMMdd-HHmmss').html"
python manage.py review_coin_fields --plan "$plan" --output "$out" --settings=config.settings.dev
if ($LASTEXITCODE -eq 0) { Invoke-Item "$out" }
```

Если план находится в merge263, укажите его фактическую папку.
Используйте тот же plan.json для последующих команд. Новый файл показывает
только пары и выбор полей. Для полного отчёта запустите preview_coin_merge
с исходными файлами и новой папкой --output. Обе страницы используют обновлённый шаблон.
При нуле спорных полей можно скачать JSON с пустым decisions или пропустить --fields.
Непроверенные пары сначала разберите на шаге 262 и пересоздайте план.
Выбор источника есть только в строках расхождений подтверждённых пар.
Фотографии сравниваются по наличию сторон. Личные данные не выкладывайте на сайт.

Сохраните mooneta-field-decisions.json в F:\Projects\mooneta.ru.
При повторном открытии используйте «Загрузить решения». Выгрузки и базы не меняются.

## Откат и коммит

```powershell
python "$patch\apply_patch.py" --rollback
```

Коммит после установки, если решили оставить исправление

```powershell
$files = (Get-Content "$patch\manifest.json" -Raw | ConvertFrom-Json).PSObject.Properties.Name
git add -- $files
git commit -m "шаг 264а: показывать выбор полей и причины отсутствия расхождений"
```
