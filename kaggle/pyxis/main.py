def agent(observation, configuration):
    masks = observation["actionMask"]
    return {"investments": [1 if slot[1] else 0 for slot in masks["investments"]]}
