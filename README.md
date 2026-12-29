# dog-feeder-monitor

Usa uma câmara com RTSP (por exemplo, uma Tapo C110) para confirmar que o alimentador automático do cão deitou a ração. Se cair pouco ou nada, ou se a câmara falhar, termina com um código de erro, para que o agendador de tarefas te envie um e-mail. Se correr bem, não incomoda.

![Exemplos ilustrados: taça vazia, dose normal, dose a menos e infravermelhos](docs/exemplos.svg)

*Desenhos ilustrativos. O círculo a tracejado é a zona analisada.*

## Como funciona

```mermaid
flowchart TD
    A["Agendador de tarefas, 1 minuto antes da refeição"] --> B["Lê o vídeo da câmara"]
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
    X --> M["O agendador envia um e-mail"]
    Y --> M
```

1. Um minuto antes de cada refeição, lê o vídeo da câmara (2 imagens por segundo, durante 3 minutos).
2. Mede a parte da taça com textura de ração. Ignora as imagens em que o cão está a tapar a taça ou a comer.
3. Converte essa medida em gramas, com base na tua calibração, e desconta o que já lá estava.
4. Escreve o resultado, guarda uma fotografia em `data/` e termina com o código 0 (ok), 1 (falha) ou 2 (inconclusivo).
5. Se o código não for 0, o agendador envia o texto do resultado por e-mail. Também avisa se o próprio Docker falhar.

## Instalação

Precisa de uma máquina sempre ligada, na mesma rede da câmara, com Docker (incluindo o Docker Compose) e um agendador de tarefas: um servidor, um mini-PC ou uma NAS.

1. Cria na câmara um utilizador para o RTSP (nas Tapo, é a **Conta da câmara**, nas definições avançadas da app). Convém também fixar o IP da câmara no router.
2. Descarrega o [ZIP do projeto](https://github.com/gonced8/dog-feeder-monitor/archive/refs/heads/main.zip), extrai-o e muda o nome da pasta para `dog-feeder-monitor`.
3. Lá dentro, cria uma pasta vazia chamada `data`, copia `config.example.toml` para `config.toml` e preenche o endereço da câmara. O ficheiro fica com a password, por isso limita o acesso à pasta.
4. Copia a pasta para a máquina onde vai correr.
5. Constrói a imagem (ver abaixo como correr os comandos):

   ```bash
   docker compose build
   ```

6. Com a câmara no sítio definitivo, tira uma fotografia e abre `data/snapshot.jpg`. Ajusta `[bowl]` no `config.toml` e repete, até o círculo ficar no **fundo** da taça, sem apanhar o rebordo:

   ```bash
   docker compose run --rm -T alimentador snapshot
   ```

7. Calibra e agenda as verificações (ver abaixo).

### Como correr os comandos

**Com terminal:** corre-os dentro da pasta do projeto.

**Sem terminal** (por exemplo, numa NAS gerida pelo browser): cria no agendador uma tarefa que só executas à mão, com um utilizador que possa usar o Docker. Em cada passo, troca o comando do meio. O resultado fica em `data/log.txt`:

```bash
cd /caminho/para/dog-feeder-monitor && docker compose build > data/log.txt 2>&1
```

Se o agendador não encontrar o `docker`, usa o caminho completo, por exemplo `/usr/local/bin/docker`.

## Calibração

Começa pela taça vazia:

```bash
docker compose run --rm -T alimentador calibrate 0
```

Depois deixa o alimentador largar uma quantidade pequena, uma normal e uma dupla (esta serve para quando sobra ração da refeição anterior). Em cada uma, corre o mesmo comando com o **peso real** em gramas em vez de `0`.

Faz tudo duas vezes, com luz e às escuras, com a câmara em infravermelhos. O modo é detetado automaticamente, e um modo por calibrar dá erro na verificação. Se mudares a câmara, a taça ou o círculo, apaga `data/calibration.json` e recalibra.

Para saber quantos gramas dá cada dose do alimentador, vê o [exemplo de medição](docs/doses.md).

## Agendamento

Cria uma tarefa diária por refeição, **1 minuto antes** de a ração cair. Por exemplo:

| Refeição | Hora da tarefa |
|---|---|
| 07:00 | 06:59 |
| 12:00 | 11:59 |
| 17:00 | 16:59 |
| 23:00 | 22:59 |

O comando é sempre o mesmo, em que 55 são os gramas esperados:

```bash
cd /caminho/para/dog-feeder-monitor && docker compose run --rm -T alimentador check 55
```

**Agendador com avisos por e-mail:** ativa o envio **só quando a tarefa termina com erro**. Aqui não redireciones o resultado para um ficheiro, para ele ir no e-mail.

**cron:** só envia e-mail se a máquina o tiver configurado, e fá-lo sempre que há texto. Por isso, mostra o resultado só em caso de erro:

```cron
MAILTO=o-teu-email@example.com
59 6,11,16,22 * * * cd /caminho/para/dog-feeder-monitor && { r=$(docker compose run --rm -T alimentador check 55 2>&1) || echo "$r"; }
```

Para testar o aviso, executa a verificação pelo agendador com a taça vazia, fora da hora da refeição: ao fim de 3 minutos deves receber um e-mail.

A hora do alimentador e a da máquina têm de estar certas. Se mudares uma refeição, muda também a tarefa.

## Limitações

- Distingue "nada", "cerca de metade" e "normal", mas não 45 g de 50 g.
- Se o cão tapar a taça desde o primeiro instante, o resultado é inconclusivo e recebes um e-mail, mesmo que a ração tenha caído.
- Se a máquina ou a internet falharem, não há aviso nenhum.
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
