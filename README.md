# Clonar en tu directorio actual
gh repo clone ediedrich/boletines-salta
cd boletines-salta

# Crear el README.md desde el portapapeles (después de copiar el texto)
Get-Clipboard | Out-File -FilePath .\README.md -Encoding utf8

# Subir el cambio
git add README.md
git commit -m "Agrega README.md con descripción y guía de uso del repositorio"
git push
