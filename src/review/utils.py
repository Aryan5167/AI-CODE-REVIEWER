import re
from typing import Dict

def parse_diff(diff_str: str) -> Dict[int, int]:
    lines = diff_str.split('\n')
    mapping = {}
    
    # Initialize as None to distinguish "Line 0" from "No Header Yet"
    current_file_line = None
    
    header_pattern = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")

    for i, line in enumerate(lines):
        diff_index = i + 1 
        
        # Check for Header
        match = header_pattern.match(line)
        if match:
            # We are just before the start line (Start - 1)
            current_file_line = int(match.group(1)) - 1
            continue

        # If we haven't seen a header yet, skip metadata lines
        if current_file_line is None:
            continue

        # Processing Content
        # Context ( ) and Addition (+) increment the line counter
        if line.startswith(" ") or line.startswith("+"):
            current_file_line += 1
            mapping[diff_index] = current_file_line
            
        # Deletion (-) is ignored for line counting
        elif line.startswith("-"):
            pass
            
    return mapping