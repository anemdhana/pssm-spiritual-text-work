import browser_cookie3
from requests import Session
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api.formatters import TextFormatter

def download_subtitles_with_cookies(video_id, output_filename="subtitles.txt"):
    video_id = video_id.strip()
    print(f"🔄 Extracting Chrome cookies to bypass YouTube block for ID: {video_id}...")
    
    try:
        # Create a custom web session
        session = Session()
        
        # Load your live Chrome cookies directly into the session
        # This makes the script look identical to your actual desktop browser
        chrome_cookies = browser_cookie3.chrome(domain_name='.youtube.com')
        session.cookies.update(chrome_cookies)
        
        # Inject the authenticated session into the transcript API client
        api = YouTubeTranscriptApi(http_client=session)
        
        # Fetch the transcript
        transcript_list = api.list(video_id)
        transcript = transcript_list.find_transcript(['en']).fetch()
        
        # Format and save text
        formatter = TextFormatter()
        clean_text = formatter.format_transcript(transcript)
        
        with open(output_filename, "w", encoding="utf-8") as file:
            file.write(clean_text)
            
        print(f"🟢 Success! Bypassed block and saved subtitles to '{output_filename}'")
        
    except Exception as e:
        print(f"🔴 Failed: {e}")
        print("\n💡 Troubleshooting Tips:")
        print("1. Make sure Google Chrome is closed or not actively locking its cookie database.")
        print("2. Open Chrome, go to YouTube, and make sure you are actively logged in or have resolved any CAPTCHAs manually first.")

if __name__ == "__main__":
    # Test with target video ID
    target_id = "dQw4w9WgXcQ"
    download_subtitles_with_cookies(target_id)
