# dog-feeder-monitor

Usa uma câmara com RTSP (por exemplo, uma Tapo C110) para confirmar que o alimentador automático do cão deitou a ração. Se cair pouco ou nada, ou se a câmara falhar, termina com um código de erro, e o Agendador de Tarefas da Synology envia um e-mail. Se correr bem, não incomoda.

![Exemplos ilustrados: taça vazia, dose normal, dose a menos e infravermelhos](docs/exemplos.svg)

*Desenhos ilustrativos. O círculo a tracejado é a zona analisada.*

## Como funciona

```mermaid
flowchart TD
    A["Agendador de Tarefas, 1 minuto antes da refeição"] --> B["Lê o vídeo da câmara"]
    B --> C{"A câmara respondeu?"}
    C -->|Não| X["Falha: código 1"]
    C -->|Sim| D["Recorta a taça e ignora imagens com movimento"]
    D --> E{"Viu a taça antes e depois?"}
    E -->|Não| Y["Inconclusivo: código 2"]
    E -->|Sim| F["Estima os gramas que caíram"]
    F --> G{"Caiu pelo menos 60% do esperado?"}
    G -->|Sim| H["OK: código 0, sem aviso"]
    G -->|"Não, e a taça esteve visível"| X
    G -->|"Não, mas algo a tapou"| Y
    X --> M["O DSM envia um e-mail"]
    Y --> M
```

1. Um minuto antes de cada refeição, lê o vídeo da câmara (2 imagens por segundo, durante 3 minutos).
2. Mede a parte da taça com textura de ração. Ignora as imagens em que o cão está a tapar a taça ou a comer.
3. Converte essa medida em gramas, com base na tua calibração, e desconta o que já lá estava.
4. Escreve o resultado, guarda uma fotografia em `data/` e termina com o código 0 (ok), 1 (falha) ou 2 (inconclusivo).
5. Se o código não for 0, o Agendador de Tarefas envia o texto do resultado por e-mail. Também avisa se o próprio Docker falhar.

## Instalação

Precisa de Docker (na Synology, o pacote Container Manager).

1. Na app Tapo, cria uma **Conta da câmara** nas definições avançadas da câmara. Convém também fixar o IP da câmara no router.
2. Copia a configuração de exemplo e preenche-a:

   ```bash
   cp config.example.toml config.toml && chmod 600 config.toml && mkdir -p data
   ```

3. Constrói a imagem:

   ```bash
   docker compose build
   ```

4. Tira uma fotografia e abre `data/snapshot.jpg`. Ajusta `[bowl]` até o círculo ficar no **fundo** da taça, sem apanhar o rebordo:

   ```bash
   docker compose run --rm alimentador snapshot
   ```

5. Calibra e cria as tarefas agendadas (ver abaixo).

## Calibração

Pesa a ração, espalha-a como o alimentador a deixa e regista cada quantidade. Começa pela taça vazia:

```bash
docker compose run --rm alimentador calibrate 0
```

Repete com 25, 50, 60 e 100 (esta última serve para quando sobra ração da refeição anterior). Depois faz tudo outra vez às escuras, com a câmara em infravermelhos: o modo é detetado automaticamente. Se mudares a câmara, a taça ou o círculo, apaga `data/calibration.json` e recalibra.

Para saber quantos gramas dá cada dose do alimentador, vê o [exemplo de medição](docs/doses.md).

## Tarefas agendadas

1. No DSM, configura o e-mail em **Painel de Controlo > Notificação** e envia uma mensagem de teste.
2. Em **Painel de Controlo > Agendador de Tarefas**, cria uma tarefa diária de **script definido pelo utilizador** por refeição, com o utilizador `root`, **1 minuto antes** de a ração cair:

   | Refeição | Hora da tarefa |
   |---|---|
   | 07:00 | 06:59 |
   | 12:00 | 11:59 |
   | 17:00 | 16:59 |
   | 23:00 | 22:59 |

3. Em cada uma, usa este comando, em que 55 são os gramas esperados:

   ```bash
   cd /volume1/scripts/dog-feeder-monitor && docker compose run --rm -T alimentador check 55
   ```

4. Ativa o envio dos detalhes por e-mail **só quando o script terminar de forma anormal**.

Para testar o aviso, executa uma tarefa à mão com a taça vazia, fora da hora da refeição: ao fim de 3 minutos deves receber um e-mail. Se der `docker: command not found`, usa `/usr/local/bin/docker`.

A hora do alimentador e a da NAS têm de estar certas. Se mudares uma refeição, muda também a tarefa.

## Limitações

- Distingue "nada", "cerca de metade" e "normal", mas não 45 g de 50 g.
- Se o cão tapar a taça desde o primeiro instante, o resultado é inconclusivo e recebes um e-mail, mesmo que a ração tenha caído.
- Se a NAS ou a internet falharem, não há aviso nenhum.
- O e-mail só leva texto. A fotografia fica em `data/`.
- Não substitui alguém que possa ir ver o cão.

## Testes

`tests/simulate.py` gera vídeos simulados (dose normal, falha, cão a comer, infravermelhos, câmara em baixo) e confirma os códigos de saída:

```bash
docker compose build && docker compose run --rm --entrypoint python -v ./tests/simulate.py:/simulate.py:ro alimentador /simulate.py
```

## Privacidade

`config.toml` (password da câmara) e `data/` (fotografias da casa) estão no `.gitignore`. Nunca os publiques.

## Licença

[GPL-3.0](LICENSE)
