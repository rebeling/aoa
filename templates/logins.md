# Logins

Private. Read by `aoa-cli login <words>`: finds the row whose name, environment or URL contains every word, runs the command on the server through ssh, prints the link, copies it and opens the browser. A row without a command just opens the URL.

Rules for a row: only hosts, folders and commands you ran by hand once. A `|` inside a command is written `\|`. The command must print the link.

| Name | Env | URL | Server (ssh) | Command | Note |
|---|---|---|---|---|---|
| shop portal | dev | https://shop.dev.example.com | root@dev.example.com | `cd /var/www/shop && vendor/bin/drush uli --uri=https://shop.dev.example.com` | example row, replace it |
