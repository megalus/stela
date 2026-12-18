from django.shortcuts import render
from stela import env


# Create your views here.
def home(request):
    # return a simple inline html here
    return render(
        request,
        "home.html",
        {"env": env.current_environment, "secret": env.MY_SECRET},
    )
