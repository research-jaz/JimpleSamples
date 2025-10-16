import os

total_chars = 0
file_count = 0

for dir in os.listdir('.'):
    if not os.path.isdir(dir):
        continue
    for filename in os.listdir(dir):
        if filename.endswith('.jimple'):
            with open(dir + "/" + filename, 'r') as f:
                content = f.read()
            
            chars = len(content)
            tokens_estimate = chars / 4
            total_chars += chars
            file_count += 1
            print(f"{filename}: ~{tokens_estimate:.0f} tokens")

print(f"\nEstimate: ~{total_chars/4:.0f} tokens across {file_count} files")
