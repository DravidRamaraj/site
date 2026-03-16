import pandas as pd
import questionary
import paramiko
import os
import re

def xtract():
    cmd2 = f"ltahdr -i {file_name} -g"
    stdin, stdout, stderr = ssh.exec_command(cmd2)
    output2 = stdout.read().decode()
    errors2 = stderr.read().decode()

    if errors2:
        print(f"errors2 : {errors2}")
        
    antennas = set()
    for line in output2.splitlines():
        if line.startswith("SMP"):
            ant = line.split("=")[1].split()[0]
            if ant!="None":
                antennas.add(ant)

    print(f"ANTENNAS USED: {sorted(antennas)}")

    scan_input = input("Enter scan number or range [n,m] (default ALL scans): ").strip()
    
    if scan_input=="":
        scans = ""
    elif scan_input.startswith("[") and scan_input.endswith("]"):
        n, m = map(int, scan_input.strip("[]").split(","))
        scans = list(range(n, m+1))
    else:
        scans = [int(scan_input)]

    print("Selected scans:", scans)

    objects = input("object(if SCAN is entered leave object empty)(use \".\" for selecting all objects):")
    #HAVE TO CHECK THE MATCHING OF SCAN NUMBER GIVEN AND IT'S CORRESPONDING OBJECT GIVEN IF BOTH ARE ENTERED.

    baselines = input("Baselines needed(if left empty NONE is selected):")
    antenna_needed = input("Antennas needed: ")
    #HAVE TO CHECK THE MATCHING OF BASELINES GIVEN AND IT'S CORRESPONDING ANTENNAS GIVEN IF BOTH ARE ENTERED.
    
    out_file = input("Output file name (to be saved as):")
    output_file_name = out_file

    command = f"""
    xtract <<DRAVID
    in         = {file_name}
    out        = {out_file}
    scans      = {scans}
    object     = {objects}
    timestamps = 
    baselines  = {baselines}
    channels   = 0,2047,1
    antennas   =
    integtime  =
    normalize  =
    fmt        = "chan{{cno;base{{a%11.4f;p%7.1f}};\\n}}"
    go
    DRAVID
    """

    #xtract_cmd, once runs error free the .txt is saved in the host
    stdin, stdout, stderr = ssh.exec_command(command)
    exit_status = stdout.channel.recv_exit_status()

    output = stdout.read().decode()
    errors = stderr.read().decode()

    print("STDOUT:\n", output)
    print("STDERR:\n", errors)

def to_local_machine():
    
    local_directory = input("Store the converted file to:").strip('\'"')
    os.makedirs(local_directory, exist_ok=True)
    local_path = os.path.join(local_directory, output_file_name)

    sftp = ssh.open_sftp()
    sftp.get(output_file_name,local_path)
    
    
    
#LOGIN PAGE CREDS START
# host = "astro1"
# username = "rdravid"
# password = "Rdravid#2026" 

username = input("Username:")
password = input("password:")
host = input("Host:")
#LOGIN PAGE END

print("IF LOCAL enter L, REMOTE enter R")
access_from = input("File Access from(LOCAL/REMOTE):").upper() #IN A DROPDOWN FORMAT

file_name = ""
output_file_name = "" #will be asked in xtract function

if access_from=='LOCAL' or access_from=="L":
    local_folder_in = input("Local file directory: ").strip('\'"')
    local_folder_in = os.path.normpath(local_folder_in)
    file_dir, file_name =  os.path.split(local_folder_in)
    file_name = file_name
    remote_path = f"./{file_name}"
    
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    ssh.connect(hostname=host,username=username, password=password)
    sftp = ssh.open_sftp()
    print("Uploading:",file_name)
    sftp.put(local_folder_in,remote_path)#replacing remote_path with file_name will work the same, it's used to maintain directory of server
    print("Done uploading")
    print("Information about the file:")
    
    cmd1 = f"ltahdr -i {file_name}"
    stdin, stdout,stderr = ssh.exec_command(cmd1)
    exit_status = stdout.channel.recv_exit_status()
    output1 = stdout.read().decode()
    errors1 = stderr.read().decode()
    if errors1:
        print(f"errors1: {errors1}")
        
    lines = output1.splitlines()
    filtered_lines = [line for line in lines if not line.strip().startswith("VERSION")]
    print("\n".join(filtered_lines))

    xtract() #FOR EXECUTING xtract
    #ask for storing back to the local machine

if access_from=="REMOTE" or access_from=='R':
    
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    ssh.connect(hostname=host, username = username, password=password)
    cmd1 =  "ls -lh" #"ls *.lta" #"ls -ltrh" 
    stdin, stdout, stderr = ssh.exec_command(cmd1)
    output1 = stdout.read().decode()
    errors1 = stderr.read().decode()
    if errors1:
        print(f"errors1: {errors1}")
        
    print("list of folders and files:")
    print(output1)
    #FILE SELECTION HAS TO BE ADDED HERE, THE SELECTED FILE WILL BE SAVED TO file_name
    #file_name = 
    xtract() #FOR EXECUTING xtract