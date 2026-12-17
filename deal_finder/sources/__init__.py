from . import akcniceny, kupi, letakomat

# Pořadí = priorita při odstraňování duplicit (kupi má nejlepší data).
SOURCES = {
    "kupi": kupi,
    "akcniceny": akcniceny,
    "letakomat": letakomat,
}
